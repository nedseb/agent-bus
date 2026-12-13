// Wakes idle Copilot chats for agent-bus: links wake.js to VS Code and to the helper `agent-bus-vscode-wake`.
const { spawn } = require("node:child_process");
const os = require("node:os");
const path = require("node:path");
const readline = require("node:readline");
const vscode = require("vscode");
const { Waker } = require("./wake.js");

const HELPER = path.join(os.homedir(), ".local", "bin", "agent-bus-vscode-wake");
const RESTART_MS = 60_000;
const ANSWER_MS = 15_000;

const mode = () => vscode.workspace.getConfiguration("agentBus").get("wakeCopilot", "off");
const activeTab = () => vscode.window.tabGroups.activeTabGroup.activeTab;

// VS Code has no public type for the tab of a chat: it is one that it describes with none of these
const PUBLIC_TABS = [
  vscode.TabInputText,
  vscode.TabInputTextDiff,
  vscode.TabInputCustom,
  vscode.TabInputWebview,
  vscode.TabInputNotebook,
  vscode.TabInputNotebookDiff,
  vscode.TabInputTerminal,
];
const isChat = (tab) => tab.input !== undefined && !PUBLIC_TABS.some((type) => tab.input instanceof type);
const describe = (tab) => ({ label: tab.label, chat: isChat(tab) });

const ui = {
  activeTab: () => {
    const tab = activeTab();
    return tab && describe(tab);
  },
  tabs: () => vscode.window.tabGroups.all.flatMap((group) => group.tabs.map(describe)),
  open: (uri) => vscode.commands.executeCommand("vscode.open", vscode.Uri.parse(uri, true), { preview: false }),
  send: (query) => vscode.commands.executeCommand("workbench.action.chat.open", { query, preserveInput: true }),
  moveToPanel: () => vscode.commands.executeCommand("workbench.action.chat.openInSidebar"),
  closeActiveTab: () => vscode.window.tabGroups.close(activeTab()),
  focusEditor: () => vscode.commands.executeCommand("workbench.action.focusActiveEditorGroup"),
  ask: async (message) => (await vscode.window.showInformationMessage(message, "Wake", "Not now")) === "Wake",
  warn: (message) => void vscode.window.showWarningMessage(message),
};

/** The helper process, which talks to the bus and reads the database of VS Code. */
class Helper {
  constructor(database, folders, log) {
    Object.assign(this, { database, folders, log, answers: new Map() });
  }

  start(waker) {
    const args = ["--db", this.database, ...this.folders.flatMap((folder) => ["--folder", folder])];
    const child = spawn(HELPER, args, { stdio: ["pipe", "pipe", "pipe"] });
    this.child = child;
    child.on("error", (error) => this.log(`helper: ${error.message}`));
    child.stdin.on("error", () => {}); // it has ended: see "close"
    readline.createInterface({ input: child.stderr }).on("line", (line) => this.log(`helper: ${line}`));
    readline.createInterface({ input: child.stdout }).on("line", (line) => {
      const event = JSON.parse(line);
      if (event.type === "pending") waker.pending(event.wakes).catch((error) => this.log(String(error)));
      else if (event.type === "claimed") this.answer(`claim ${event.agent}`, event.wake);
      else if (event.type === "checked") this.answer(`check ${event.agent}`, event.ok);
      else if (event.type === "unconfirmed") waker.unconfirmed(event.agent);
    });
    child.on("close", () => {
      if (this.child !== child) return; // stopped on purpose
      for (const key of [...this.answers.keys()]) this.answer(key, null);
      void waker.pending([]);
      this.timer = setTimeout(() => this.start(waker), RESTART_MS);
    });
  }

  stop() {
    clearTimeout(this.timer);
    const child = this.child;
    this.child = undefined;
    child?.stdin.end(); // it then ends
  }

  write(command) {
    if (this.child?.stdin.writable) this.child.stdin.write(`${JSON.stringify(command)}\n`);
  }

  answer(key, value) {
    this.answers.get(key)?.(value);
    this.answers.delete(key);
  }

  /** Write a command and wait for its answer; null if the helper does not answer. */
  request(type, agent) {
    const key = `${type} ${agent}`;
    return new Promise((resolve) => {
      this.answers.set(key, resolve);
      setTimeout(() => this.answers.get(key) === resolve && this.answer(key, null), ANSWER_MS);
      this.write({ type, agent });
    });
  }

  claim(agent) {
    return this.request("claim", agent);
  }

  check(agent) {
    return this.request("check", agent);
  }

  undo(agent) {
    this.write({ type: "undo", agent });
  }

  sent(agent) {
    this.write({ type: "sent", agent });
  }

  decline(agent, ids) {
    this.write({ type: "decline", agent, ids });
  }
}

function activate(context) {
  const output = vscode.window.createOutputChannel("agent-bus", { log: true });
  const log = (line) => output.info(line);
  // …/User/globalStorage/<this extension> → …/User/globalStorage/agent-host.db
  const database = path.join(path.dirname(context.globalStorageUri.fsPath), "agent-host.db");
  let waker;
  let helper;

  const stop = () => {
    waker?.stop();
    helper?.stop();
    helper = waker = undefined;
  };
  const restart = () => {
    stop();
    const folders = (vscode.workspace.workspaceFolders ?? [])
      .filter((folder) => folder.uri.scheme === "file")
      .map((folder) => folder.uri.fsPath);
    if (mode() === "off" || !folders.length) return;
    log(`mode: ${mode()}, folders: ${folders.join(", ")}`);
    helper = new Helper(database, folders, log);
    waker = new Waker({ ui, helper, mode, focused: () => vscode.window.state.focused, log });
    helper.start(waker);
  };

  context.subscriptions.push(
    output,
    { dispose: stop },
    vscode.workspace.onDidChangeConfiguration((event) => event.affectsConfiguration("agentBus") && restart()),
    vscode.workspace.onDidChangeWorkspaceFolders(restart),
    vscode.window.onDidChangeWindowState(() => void waker?.consider()),
  );
  restart();
}

module.exports = { activate };

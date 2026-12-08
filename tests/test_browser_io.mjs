import assert from "node:assert/strict";
import { test } from "node:test";

globalThis.location = new URL("https://example.test/editor/");
const { decode, getTheme, listPage, readDroppedInstallation, writableFolder } = await import("../web/io.js");

function directory(name, children, canList = true) {
  const child = (name, kind, resolve, reject) => {
    const entry = children.find(entry => entry.name === name && entry[kind]);
    if (entry) resolve(entry);
    else reject(new DOMException("Missing entry", "NotFoundError"));
  };
  return {
    name,
    isDirectory: true,
    getDirectory: (name, _options, resolve, reject) => child(name, "isDirectory", resolve, reject),
    getFile: (name, _options, resolve, reject) => child(name, "isFile", resolve, reject),
    createReader() {
      assert.ok(canList, `Unexpected directory traversal of ${name}`);
      let offset = 0;
      return {
        readEntries(resolve) {
          resolve(children.slice(offset, offset + 100));
          offset += 100;
        },
      };
    },
  };
}

function file(name, content = "") {
  return { name, isFile: true, file: resolve => resolve(new File([content], name)) };
}

test("dropped installations read selected directories on demand and remain read-only", async () => {
  const replays = Array.from({ length: 103 }, (_, i) => file(`Replay ${i + 1}.WAgame`));
  const root = directory("Worms Armageddon", [
    directory("DATA", [
      directory("Level", [directory("Cheese", [file("Level.dir", "archive")], false)]),
    ], false),
    directory("User", [
      directory("SavedLevels", [file("Test.LEV")], false),
      directory("Games", [directory("Nested", [], false), ...replays]),
    ]),
    directory("Unrelated", [], false),
  ], false);
  const installation = await readDroppedInstallation(root);
  assert.equal(installation.readOnly, true);
  assert.equal(await writableFolder(installation.saved), false);
  assert.equal(new TextDecoder().decode(decode(await getTheme(installation, "cheese"))), "archive");
  const page = await listPage(installation.games, "games", 10, 10);
  assert.equal(page.pages, 11);
  assert.deepEqual(page.entries.map(item => item.name), [100, 101, 102, 103].map(i => `Replay ${i}.WAgame`));
});

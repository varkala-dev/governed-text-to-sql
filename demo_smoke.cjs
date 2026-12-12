"use strict";
// Execute real UI code with a minimal DOM double; not a CSS/layout test.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
class El {
  constructor(tag) {
    this.tag = tag;
    this.textContent = "";
    this.children = [];
    this.attrs = {};
    this.events = {};
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, fn) { this.events[name] = fn; }
  find(fn) {
    if (fn(this)) return this;
    for (const item of this.children) {
      const match = item.find(fn);
      if (match) return match;
    }
  }
}
const html = fs.readFileSync("index.html", "utf8");
const [, json] = html.match(/<script type="application\/json" id="payload">([^]*?)<\/script>/);
const [, js] = html.match(/<script>([^]*?)<\/script>/);
const ids = Object.fromEntries(["payload", "case-list", "detail", "announce", "metrics"].map(id => [id, new El("div")]));
ids.payload.textContent = json;
vm.runInNewContext(js, {document: {getElementById: id => ids[id], createElement: tag => new El(tag)}});
const status = (title) => ids.detail.find(el => el.textContent === title);
const buttons = ids["case-list"].children;
assert.equal(buttons.length, 7);
buttons.forEach(button => {
  button.events.click();
  assert.equal(button.attrs["aria-pressed"], "true");
  assert(status(button.textContent));
});
buttons[0].events.click();
assert(status("Caller scope: north"));
assert(ids.detail.find(el => el.tag === "td" && el.textContent === "3"));
buttons[1].events.click();
assert(status("Caller scope: south"));
assert(ids.detail.find(el => el.tag === "td" && el.textContent === "2"));
buttons[4].events.click();
assert(status("No SQL ran"));
assert(!ids.detail.find(el => el.tag === "table"));
buttons[6].events.click();
assert(status("No matching amount"));
assert.equal(ids.metrics.children.length, 3);
console.log("Demo: seven interactive replays, distinct caller scopes, abstention, and null result tested.");

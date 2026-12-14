import assert from "node:assert/strict";
import fs from "node:fs";

global.document = {documentElement: {lang: "en"}};
const {CONTENT_TRANSLATIONS, TRANSLATIONS, loadInterfaceMode, localeFromPrimaryLanguage, saveInterfaceMode, setLocale, t} =
  await import("../../src/lingua/static/i18n.js");

const englishKeys = Object.keys(TRANSLATIONS.en).sort();
for (const locale of ["es", "hi"]) {
  assert.ok(englishKeys.every((key) => key in TRANSLATIONS[locale]), `${locale} misses UI keys`);
}

setLocale("es");
assert.equal(t("learn.ready", {name: "Ana"}), "¿Listo para practicar, Ana?");
assert.equal(t("missing.key"), "missing.key");
setLocale("hi");
assert.equal(document.documentElement.lang, "hi");
assert.equal(localeFromPrimaryLanguage("Hindi"), "hi");
assert.equal(localeFromPrimaryLanguage("Spanish"), "es");
assert.equal(localeFromPrimaryLanguage("Tamil"), "en");
const stored = new Map();
const storage = {getItem: (key) => stored.get(key) || null, setItem: (key, value) => stored.set(key, value)};
assert.equal(loadInterfaceMode(storage), "follow");
saveInterfaceMode(storage, "english");
assert.equal(loadInterfaceMode(storage), "english");

const contentFiles = {
  scenario: "src/lingua/data/curriculum.json",
  skill: "src/lingua/data/skills.json",
  lesson: "src/lingua/data/lessons.json",
};
for (const [kind, path] of Object.entries(contentFiles)) {
  const items = JSON.parse(fs.readFileSync(path, "utf8"));
  const idField = `${kind}_id`;
  const titleField = kind === "skill" ? "name" : "title";
  for (const locale of ["es", "hi"]) {
    for (const item of items) {
      assert.ok(CONTENT_TRANSLATIONS[locale][`${kind}.${item[idField]}.${titleField}`]);
      assert.ok(CONTENT_TRANSLATIONS[locale][`${kind}.${item[idField]}.description`]);
    }
  }
}

console.log("i18n tests passed");

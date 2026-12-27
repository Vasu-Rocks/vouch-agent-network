// The Settings page: choose the AI model. The key goes straight to the server and is not kept here.

import { $ } from "./dom.js";

let send = null;

async function choose(body, button) {
  const label = button.textContent;
  button.disabled = true;
  button.textContent = "Checking…";
  await send("/ai", body);
  button.textContent = label;
  button.disabled = false;
}

export function setUpSettings(given) {
  send = given;
  $("ai-claude").addEventListener("submit", (event) => {
    event.preventDefault();
    const key = $("ai-key").value.trim();
    $("ai-key").value = "";
    choose({ use: "claude", key }, $("ai-use-claude"));
  });
  $("ai-use-ollama").addEventListener("click", () => choose({ use: "ollama" }, $("ai-use-ollama")));
  $("ai-off").addEventListener("click", () => choose({ use: "nothing" }, $("ai-off")));
}

export function showSettings(visible, ai, isPublic, allowed) {
  $("settings").hidden = !visible;
  if (!visible) return;
  const text = ai?.model ? `Now using ${ai.model}` : "No AI model is on";
  if ($("ai-now").textContent !== text) $("ai-now").textContent = text;
  $("ai-now").className = `status ${ai?.model ? "good" : ""}`;
  $("ai-ollama-local").hidden = $("ai-use-ollama").hidden = !ai?.allow_ollama;
  $("ai-ollama-public").hidden = Boolean(ai?.allow_ollama);
  $("ai-key-public").hidden = !isPublic;
  $("ai-off").hidden = !ai?.model;
  const changeable = allowed && Boolean(ai);
  for (const id of ["ai-key", "ai-use-claude", "ai-use-ollama", "ai-off"]) {
    if ($(id).textContent !== "Checking…") $(id).disabled = !changeable;
  }
}

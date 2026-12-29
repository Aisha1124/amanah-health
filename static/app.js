// Amanah Health frontend. Talks to the same origin only.
// Her words are only ever inserted as text (textContent), never as HTML.
"use strict";

const $ = (id) => document.getElementById(id);

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (cls) node.className = cls;
  return node;
}

function line(parent, label, value) {
  const p = el("p");
  p.append(el("strong", label + " "), el("span", value));
  p.lastChild.dir = "auto";
  parent.append(p);
}

function describeStage(stage) {
  const li = el("li");
  li.append(el("h3", `${stage.n}. ${stage.name}`));
  if (stage.name === "guard") {
    for (const s of stage.sentences) {
      line(li, `[${s.verdict}${s.rule ? " · " + s.rule : ""}]`, `“${s.sentence}”`);
    }
  } else if (stage.name === "extract") {
    line(li, "candidates proposed:",
         `${stage.candidates.length} (${stage.used_model ? "model + rules" : "rules only"})`);
  } else if (stage.name === "enforce") {
    for (const f of stage.kept) line(li, `kept · ${f.item} · ${f.presence}:`, `“${f.quote}”`);
    for (const d of stage.dropped) line(li, `dropped · ${d.reason} · ${d.item}:`, `“${d.quote}”`);
    if (!stage.dropped.length) li.append(el("p", "nothing dropped"));
  } else if (stage.name === "store") {
    line(li, "stored:", `${stage.findings_stored} findings, ${stage.reports_stored} clinician reports`);
  } else if (stage.name === "plan") {
    line(li, `${stage.decision.action} · ${stage.decision.rule}:`, stage.decision.rationale);
  } else if (stage.name === "verify") {
    line(li, "brief's own language:", `${stage.problems.length} problems`);
  } else if (stage.name === "render") {
    li.append(el("p", stage.record_empty ? "the record is empty" : "brief rendered"));
  }
  return li;
}

function showPlan(decision) {
  const box = $("plan");
  box.replaceChildren();
  box.append(el("p", decision.rationale, "rationale"));
  if (decision.prompts.length) {
    const ul = el("ul");
    for (const q of decision.prompts) {
      const li = el("li", q);
      li.dir = "auto";
      ul.append(li);
    }
    box.append(ul);
  }
}

async function submit(event) {
  event.preventDefault();
  const button = $("submit");
  const status = $("status");
  button.disabled = true;
  status.textContent = "Recording…";
  $("urgent").hidden = true;

  const body = {
    narrative: $("narrative").value,
    use_model: $("use-model").checked,
  };
  if ($("appointment").value) body.appointment = $("appointment").value;

  try {
    const response = await fetch("/narrative", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await response.json();
    if (response.status === 429) {
      status.textContent = "Too many messages just now. Please wait a minute and try again.";
      return;
    }
    if (!response.ok) {
      status.textContent = data.error === "invalid request"
        ? "Please check: " + data.detail.map((d) => `${d.field} ${d.problem}`).join("; ")
        : "Something went wrong. Nothing after the failed step was saved.";
      return;
    }

    const guard = data.stages.find((s) => s.name === "guard");
    const urgent = guard ? guard.sentences.filter((s) => s.verdict === "urgent") : [];
    if (urgent.length) {
      $("urgent").textContent = urgent[0].message;
      $("urgent").hidden = false;
    }
    if (data.halted) {
      status.textContent = "Nothing was recorded. Please get help now.";
      $("result").hidden = true;
      return;
    }

    const stages = $("stages");
    stages.replaceChildren(...data.stages.map(describeStage));
    const render = data.stages.find((s) => s.name === "render");
    $("brief").textContent = render ? render.brief : "";
    const plan = data.stages.find((s) => s.name === "plan");
    if (plan) showPlan(plan.decision);
    $("result").hidden = false;
    status.textContent = "Recorded.";
  } catch (err) {
    status.textContent = "Could not reach the server. Nothing was recorded.";
  } finally {
    button.disabled = false;
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("narrative-form").addEventListener("submit", submit);
  $("narrative").addEventListener("input", (e) => {
    $("count").textContent = e.target.value.length.toLocaleString();
  });
});

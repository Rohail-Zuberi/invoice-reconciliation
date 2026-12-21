// Only static application code runs here. PDF strings enter the DOM as plain text.
export default function render({ parentElement, data, setTriggerValue }) {
  const get = id => parentElement.querySelector("#" + id);
  const words = data.rows.flat();
  const review = data.review;
  const report = JSON.parse(data.report);
  const options = data.editor?.options || [];
  get("export").disabled = false;
  get("export").onclick = () => {
    const url = URL.createObjectURL(new Blob([data.report], { type: "application/json" }));
    const download = document.createElement("a");
    download.href = url;
    download.download = "invoice-review-" + report.generated_at.replace(/[^0-9]/g, "") + ".json";
    parentElement.append(download);
    download.click();
    download.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const indices = new Map(words.map((word, i) => [word, String(i)]));
  const targets = get("targets");
  const paper = get("paper");
  const canvas = get("canvas");
  const results = get("results");
  const search = get("search");
  const numeric = w => /\d/.test(w.text);
  const monetary = w => /\d[.,]\d{2}$/.test(w.text);
  let figures = true;
  let zoom = 100;
  const initial = review.findings?.find(f => f.source.length)?.source[0];
  let selected = words[initial] || words.find(monetary) || words[0];

  get("image").src = "data:image/png;base64," + data.image;
  get("page").textContent = "Page " + data.page + " of " + data.pages + " · " + data.rotation + "°";
  get("number").textContent = String(data.page);
  const blocked = !review.lines;
  const methods = {pdf: "PDF text", paddleocr: "PaddleOCR", tesseract: "Tesseract"};
  if (!blocked && data.reason) {
    get("route").hidden = false;
    get("route").textContent = methods[words[0]?.method] + " · " + data.reason;
  }
  get("status").textContent = review.status === "match" ? "Match" : "Review required";
  get("status").classList.toggle("pending", review.status === "review");
  get("reason").textContent = data.reason || review.reason;
  get("ocrDetail").textContent = data.ocrError || "";
  get("views").hidden = get("selection").hidden = get("summary").hidden = blocked;
  get("empty").hidden = !blocked;
  if (blocked && !data.reason) {
    get("unavailable").textContent = "Comparison unavailable";
    get("ocrDetail").hidden = true;
  }

  function centerWord(force = false) {
    if (!selected) return;
    const b = selected.box;
    const box = paper.getBoundingClientRect();
    const frame = canvas.getBoundingClientRect();
    if (!force && box.top + b.top * box.height >= frame.top + 10 &&
        box.top + b.bottom * box.height <= frame.bottom - 10 &&
        box.left + b.left * box.width >= frame.left + 10 &&
        box.left + b.right * box.width <= frame.right - 10) return;
    canvas.scrollTo(
      (b.left + b.right) * paper.clientWidth / 2 - canvas.clientWidth / 2,
      (b.top + b.bottom) * paper.clientHeight / 2 - canvas.clientHeight / 2
    );
  }
  function resize(value) {
    zoom = Math.min(250, Math.max(75, value));
    paper.style.width = zoom + "%";
    get("scale").textContent = zoom + "%";
    get("minus").disabled = zoom === 75;
    get("plus").disabled = zoom === 250;
    centerWord(true);
  }
  get("minus").onclick = () => resize(zoom - 25);
  get("plus").onclick = () => resize(zoom + 25);
  get("scale").onclick = () => resize(100);

  function highlight(word, refs = [Number(indices.get(word))]) {
    selected = word;
    const score = word.confidence > 0.99 ? ">99%" : Math.round(100 * word.confidence) + "%";
    const confidence = word.confidence == null ? "" : " · " + score;
    get("method").textContent = methods[word.method] + confidence;
    get("method").title = word.method === "pdf" ? "Embedded PDF text" :
      (word.method === "paddleocr" ? "Text span" : "Word") + " recognition score. Check the printed value.";
    get("value").textContent = refs.map(i => words[i].text).join(" ");
    get("correct").hidden = !get("editor").hidden || !optionFor(word);
    for (const button of parentElement.querySelectorAll("[data-index]")) {
      const active = refs.includes(Number(button.dataset.index));
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    }
  }

  const panels = { overview: "summary", lines: "comparison", text: "transcript", edits: "editor" };
  function show(view) {
    for (const [name, panel] of Object.entries(panels)) {
      get(name).setAttribute("aria-pressed", String(view === name));
      get(panel).hidden = view !== name;
    }
    if (view === "edits") {
      editField(optionFor(selected) || options[0]);
      get("editor").scrollTop = 0;
    }
    get("correct").hidden = view === "edits" || !optionFor(selected);
  }
  for (const name of Object.keys(panels)) get(name).onclick = () => show(name);

  function add(parent, tag, text, className = "") {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = className;
    parent.append(node);
    return node;
  }
  function link(button, refs) {
    button.disabled = !refs.length;
    if (!refs.length) return;
    button.dataset.index = String(refs[0]);
    button.title = "Show on invoice";
    button.onclick = () => { highlight(words[refs[0]], refs); centerWord(); };
  }

  const field = get("field");
  const replacement = get("replacement");
  const note = get("note");
  const rawText = option => option.source.map(i => words[i].text).join(" ");
  const optionFor = word => options.find(o => o.source.includes(Number(indices.get(word))));
  const fieldByPath = path => options.find(o => o.path === path);
  const changes = report.changes;

  function editField(option) {
    if (!option) return;
    field.value = option.path;
    get("raw").textContent = rawText(option);
    get("current").textContent = option.value ?? "Unknown";
    replacement.placeholder = {
      date: "YYYY-MM-DD", amount: "Amount without a currency symbol",
      quantity: "Quantity on the invoice", rate: "Percentage", currency: "Three-letter code",
      identifier: "Identifier as printed", price: "Price without a currency symbol"
    }[option.kind];
    replacement.value = note.value = "";
    get("error").hidden = true;
    get("restore").hidden = !option.changed;
    highlight(words[option.source[0]], option.source);
    centerWord();
  }

  function submit(action) {
    if (get("save").disabled || !fieldByPath(field.value)) return;
    get("save").disabled = get("restore").disabled = get("export").disabled = true;
    get("save").textContent = "Rechecking…";
    setTriggerValue("edit", {
      revision: data.editor.revision, field: field.value, action,
      value: action === "correct" ? replacement.value : "",
      reason: action === "correct" ? note.value : ""
    });
  }

  function drawEditor() {
    field.replaceChildren();
    for (const item of options) {
      const row = item.path.startsWith("lines.") ? review.lines[Number(item.path.split(".")[1])] : null;
      const label = item.label + (row ? " · " + row.sku : "") + (item.changed ? " (edited)" : "");
      add(field, "option", label).value = item.path;
    }
    get("edits").hidden = !options.length;
    get("edits").textContent = changes.length ? "Corrections (" + changes.length + ")" : "Corrections";
    get("correct").onclick = () => show("edits");
    field.onchange = () => editField(fieldByPath(field.value));
    get("save").textContent = "Apply and recheck";
    get("save").disabled = get("restore").disabled = false;
    get("correctForm").onsubmit = event => {
      event.preventDefault();
      submit("correct");
    };
    get("restore").onclick = () => submit("restore");
    const history = get("history");
    history.replaceChildren();
    get("rechecked").hidden = !changes.length;
    get("seeHistory").hidden = !changes.length;
    get("seeHistory").onclick = () => { get("editor").scrollTop = get("editor").scrollHeight; };
    if (!changes.length) return;
    const describe = change => {
      const item = fieldByPath(change.field);
      const before = change.previous ?? (item && rawText(item)) ?? "Unknown";
      return report.fields[change.field].label + " · " + before + " → " + (change.value ?? "Unknown");
    };
    const recent = changes.at(-1);
    get("rechecked").textContent = "Rechecked · " + describe(recent);
    get("rechecked").onclick = () => {
      show("edits");
      editField(fieldByPath(recent.field));
    };
    add(history, "h3", "Correction history");
    for (const change of changes.slice().reverse()) {
      const entry = add(history, "button", "", "change");
      add(entry, "strong", describe(change));
      add(entry, "span", change.reason);
      add(entry, "small", new Date(change.at).toLocaleString());
      entry.onclick = () => {
        editField(fieldByPath(change.field));
        get("editor").scrollTop = 0;
      };
    }
    const original = data.editor.initialFindings;
    add(history, "h3", "Before corrections · " + (report.initial.status === "match" ? "Match" : "Review required"));
    for (const issue of original) {
      const entry = add(history, "button", "", "originalIssue");
      add(entry, "strong", [issue.sku, issue.title, issue.delta].filter(Boolean).join(" · "));
      if (issue.observed != null) add(entry, "span", "Original value " + issue.observed);
      const option = optionFor(words[issue.source[0]]);
      if (option) {
        entry.onclick = () => { editField(option); get("editor").scrollTop = 0; };
      } else {
        link(entry, issue.source);
      }
    }
  }

  function drawReview() {
    for (const name of ["orderNet", "invoiceNet", "difference"]) get(name).textContent = review[name];
    link(get("invoiceNet"), review.invoiceSource);
    const cards = get("findings");
    cards.replaceChildren();
    if (review.status === "match") {
      const match = add(cards, "div", "", "match");
      add(match, "strong", "All " + review.lines.length + " line items match");
      add(match, "p", "Order details, quantities, prices and tax calculations agree.");
    } else {
      const count = review.findings.length;
      add(cards, "h3", count + (count === 1 ? " finding" : " findings"));
      for (const issue of review.findings) {
        const card = add(cards, "button", "", "issue");
        link(card, issue.source);
        const title = add(card, "span", "", "issue-title");
        add(title, "strong", issue.title);
        if (issue.delta) add(title, "b", issue.delta);
        const detail = add(card, "span", "", "detail");
        if (issue.sku) add(detail, "b", issue.sku);
        if (issue.expected != null) {
          const label = issue.kind === "arithmetic" ? "Calculated " :
            issue.code === "vat_rate" ? "Expected " : "Ordered ";
          add(detail, "span", label + issue.expected);
        }
        if (issue.observed != null) add(detail, "span", "Invoiced " + issue.observed);
        if (!detail.childElementCount) detail.remove();
      }
    }
    const fields = get("fields");
    fields.replaceChildren();
    for (const field of review.fields) {
      const button = add(fields, "button", "");
      add(button, "small", field.label);
      add(button, "strong", field.value || "Unknown");
      link(button, field.source);
    }
    const body = get("items");
    body.replaceChildren();
    for (const line of review.lines) {
      const row = add(body, "tr", "");
      const product = add(row, "td", "");
      link(add(product, "button", line.sku), line.skuSource);
      if (line.description) add(product, "small", line.description);
      add(row, "td", line.ordered);
      const billed = add(row, "td", "");
      link(add(billed, "button", line.quantity), line.qtySource);
      add(billed, "span", " × ");
      link(add(billed, "button", line.price), line.priceSource);
      add(row, "td", line.delta);
      for (const finding of review.findings.filter(f => f.sku === line.sku)) {
        if (finding.source.length) {
          row.querySelector('[data-index="' + finding.source[0] + '"]')?.classList.add("different");
        }
      }
    }
    get("lines").textContent = "Line items (" + review.lines.length + ")";
  }

  function listRows() {
    const query = search.value.toLowerCase().trim();
    get("figures").setAttribute("aria-pressed", String(figures));
    get("all").setAttribute("aria-pressed", String(!figures));
    results.replaceChildren();
    let count = 0;
    for (const row of data.rows) {
      if (query && !row.map(w => w.text).join(" ").toLowerCase().includes(query)) continue;
      if (!query && figures && !row.some(monetary)) continue;
      const line = document.createElement("div");
      line.className = "row";
      const lastLabel = row.findLastIndex(w => !numeric(w));
      for (const word of row) {
        const button = document.createElement("button");
        button.textContent = word.text;
        if (numeric(word)) button.className = "numeric";
        if (monetary(word)) button.classList.add("amount");
        if (lastLabel >= 0 && word === row[lastLabel + 1]) button.classList.add("trailing");
        button.dataset.index = indices.get(word);
        button.onclick = () => { highlight(word); centerWord(); };
        line.append(button);
      }
      results.append(line);
      count++;
    }
    if (!count) results.textContent = "No matching text on this page.";
    get("count").textContent = count + (count === 1 ? " row" : " rows");
    highlight(selected);
  }

  targets.replaceChildren();
  if (blocked) return;
  show("overview");
  drawEditor();
  drawReview();
  words.forEach((word, index) => {
    const b = word.box;
    const button = document.createElement("button");
    button.dataset.index = String(index);
    button.tabIndex = -1;
    Object.assign(button.style, {
      left: b.left * 100 + "%", top: b.top * 100 + "%",
      width: (b.right - b.left) * 100 + "%", height: (b.bottom - b.top) * 100 + "%"
    });
    button.onclick = () => {
      show("text");
      selected = word;
      search.value = "";
      figures = false;
      listRows();
      const active = results.querySelector(".active");
      results.scrollTop += active.getBoundingClientRect().top -
        results.getBoundingClientRect().top - results.clientHeight / 2;
    };
    targets.append(button);
  });
  search.oninput = () => {
    const query = search.value.toLowerCase().trim();
    const match = query && words.find(word => word.text.toLowerCase().includes(query));
    if (match) { selected = match; centerWord(); }
    listRows();
  };
  get("figures").onclick = () => { figures = true; search.value = ""; listRows(); };
  get("all").onclick = () => { figures = false; search.value = ""; listRows(); };
  listRows();
  if (data.editor.error) {
    const draft = data.editor.draft;
    show("edits");
    if (draft) {
      editField(fieldByPath(draft.field));
      replacement.value = draft.value;
      note.value = draft.reason;
    }
    get("error").textContent = data.editor.error;
    get("error").hidden = false;
  }
  if (initial !== undefined) {
    if (get("image").complete) centerWord();
    else get("image").onload = () => centerWord();
  }
}

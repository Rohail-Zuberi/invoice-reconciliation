// Only static application code runs here. PDF strings enter the DOM as plain text.
export default function render({ parentElement, data }) {
  const get = id => parentElement.querySelector("#" + id);
  const words = data.rows.flat();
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
  let selected = words.find(monetary) || words[0];

  get("image").src = "data:image/png;base64," + data.image;
  get("page").textContent = "Page " + data.page + " of " + data.pages + " · " + data.rotation + "°";
  get("number").textContent = String(data.page);
  get("status").textContent = data.reason ? "OCR required" : "Embedded text";
  get("status").classList.toggle("pending", Boolean(data.reason));
  get("reason").textContent = data.reason;
  get("tools").hidden = results.hidden = get("selection").hidden = Boolean(data.reason);
  get("empty").hidden = !data.reason;

  function centerWord() {
    if (!selected) return;
    const b = selected.box;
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
    centerWord();
  }
  get("minus").onclick = () => resize(zoom - 25);
  get("plus").onclick = () => resize(zoom + 25);
  get("scale").onclick = () => resize(100);

  function highlight(word) {
    selected = word;
    get("value").textContent = word.text;
    const index = indices.get(word);
    for (const button of parentElement.querySelectorAll("[data-index]")) {
      button.classList.toggle("active", button.dataset.index === index);
      button.setAttribute("aria-pressed", String(button.dataset.index === index));
    }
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
  if (data.reason) return;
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
}

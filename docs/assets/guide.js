// Use the Markdown tables as the source for both the controls and the printed page.
(() => {
  function element(tag, className, text = "") {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text;
    return node;
  }

  function restore(panel, rows, controls, result) {
    const diagrams = rows.map(row => row.cells[1].querySelector("img"));
    if (!panel.querySelector("p") || diagrams.some(img => !img)) return;
    const choice = element("img", "choice");
    panel.querySelector("p").append(choice);
    const buttons = rows.map((row, index) => {
      const button = element("button", "scenario", row.cells[0].textContent);
      button.onclick = () => {
        buttons.forEach(item => item.setAttribute("aria-pressed", item === button));
        choice.alt = diagrams[index].alt;
        choice.src = diagrams[index].src;
        result.replaceChildren(...row.cells[2].cloneNode(true).childNodes);
      };
      return button;
    });
    controls.setAttribute("role", "group");
    controls.setAttribute("aria-label", "Simulate the Kopia repository");
    controls.append(element("span", "", "Kopia repository"), ...buttons);
    buttons[0].click();
    return true;
  }

  function waves(panel, rows, controls, result) {
    const track = element("div", "wave-track");
    track.setAttribute("aria-hidden", "true");
    const dots = rows.map(row => element("b", "", row.cells[0].textContent));
    track.append(...dots);
    const range = element("input", "wave-range");
    range.type = "range";
    range.min = 0;
    range.max = rows.length - 1;
    range.value = 0;
    range.setAttribute("aria-label", "Root sync wave");
    const name = element("span", "");
    const play = element("button", "play", "▶ Play waves");
    let timer;
    function stop() {
      clearInterval(timer);
      timer = null;
      play.textContent = "▶ Play waves";
    }
    function show(index) {
      range.value = index;
      dots.forEach((dot, i) => {
        dot.className = i === index ? "current" : i < index ? "past" : "";
      });
      name.textContent = "Wave " + dots[index].textContent;
      result.replaceChildren(...rows[index].cells[1].cloneNode(true).childNodes);
      range.setAttribute("aria-valuetext", name.textContent + ", " + result.textContent);
      if (rows[index].cells[2]) {
        result.append(". ", ...rows[index].cells[2].cloneNode(true).childNodes);
      }
      if (index === rows.length - 1) stop();
    }
    range.oninput = () => {
      stop();
      show(range.valueAsNumber);
    };
    play.onclick = () => {
      if (timer) return stop();
      if (range.valueAsNumber === rows.length - 1) show(0);
      play.textContent = "Ⅱ Pause";
      timer = setInterval(() => {
        if (!range.isConnected) return stop();
        show(range.valueAsNumber + 1);
      }, 4000);
    };
    controls.append(name, range, play);
    panel.prepend(track);
    show(0);
    return true;
  }

  function routes(pair) {
    if (pair.nextElementSibling?.matches(".route-play")) return;
    const play = element("button", "route-play", "▶ Play GPU routes");
    let playing = false;
    play.onclick = () => {
      playing = !playing;
      for (const image of pair.querySelectorAll("img")) {
        image.src = image.src.split("#")[0] + (playing ? "#play" : "");
      }
      play.textContent = playing ? "■ Stop GPU routes" : "▶ Play GPU routes";
    };
    pair.after(play);
  }

  function modelRoutes(panel) {
    const controls = panel.querySelector(".lab-controls");
    if (!controls.hidden) return;
    const buttons = controls.querySelectorAll("[data-flow]");
    const caption = panel.querySelector("#caption");
    const overview = caption.textContent;
    const targets = { web: "local", plans: "local", hermes: "hub", muse: "muse", cascade: "cascade", pc: "desktop", openai: "codex" };

    function select(button) {
      const path = button.dataset.path?.split(" ");
      for (const item of panel.querySelectorAll("[data-pick], [data-link]")) {
        const nodes = (item.dataset.pick || item.dataset.link).split(" ");
        item.classList.toggle("dim", !!path && !nodes.every(id => path.includes(id)));
      }
      for (const option of buttons) option.setAttribute("aria-pressed", option === button);
      caption.textContent = button.dataset.caption || overview;
    }

    for (const button of buttons) button.onclick = () => select(button);
    for (const item of panel.querySelectorAll("[data-pick]")) {
      const flow = targets[item.dataset.pick];
      if (!flow) continue;
      item.classList.add("selectable");
      item.onclick = () => select(controls.querySelector(`[data-flow="${flow}"]`));
    }
    controls.hidden = false;
  }

  function init() {
    document.querySelectorAll(".model-routes").forEach(modelRoutes);
    for (const image of document.querySelectorAll("p > img.wide-diagram")) {
      image.parentElement.classList.add("diagram-scroll");
    }
    for (const [index, viewport] of document.querySelectorAll(".diagram-scroll").entries()) {
      if (viewport.previousElementSibling?.matches(".diagram-size")) continue;
      const toggle = element("button", "diagram-size", "Enlarge diagram");
      toggle.type = "button";
      viewport.setAttribute("role", "region");
      viewport.setAttribute("aria-label", "Scrollable diagram " + (index + 1));
      toggle.setAttribute("aria-expanded", "false");
      toggle.onclick = () => {
        const large = viewport.classList.toggle("enlarged");
        toggle.setAttribute("aria-expanded", large);
        toggle.textContent = large ? "Fit diagram to page" : "Enlarge diagram";
        viewport.tabIndex = large ? 0 : -1;
      };
      viewport.before(toggle);
    }

    for (const image of document.querySelectorAll('p > img[src*="assets/figures/memory.svg"]')) {
      routes(image.closest(".illustrations") || image.parentElement);
    }
    for (const panel of document.querySelectorAll(".wave-lab, .restore-lab")) {
      const table = panel.querySelector("table");
      if (!table || panel.querySelector(".lab-controls")) continue;
      const rows = Array.from(table.tBodies[0].rows);
      const controls = element("div", "lab-controls");
      const result = element("p", "lab-result");
      result.setAttribute("aria-live", "polite");
      const build = panel.matches(".wave-lab") ? waves : restore;
      if (!rows.length || !build(panel, rows, controls, result)) continue;
      panel.append(controls, result);
      const label = build === waves ? "Show all waves" : "Compare all outcomes";
      const toggle = element("button", "show-table", "+ " + label);
      toggle.setAttribute("aria-expanded", "false");
      toggle.onclick = () => {
        const open = panel.classList.toggle("expanded");
        toggle.setAttribute("aria-expanded", open);
        toggle.textContent = open ? "− Hide table" : "+ " + label;
      };
      panel.append(toggle);
      panel.append(panel.querySelector(".md-typeset__scrollwrap") || table);
      panel.classList.add("interactive");
    }
  }

  if (window.document$) window.document$.subscribe(init);
  else init();
})();

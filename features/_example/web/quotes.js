// Loaded as a module, so names here never clash with other features.
const { esc, api, post, toast, icon } = Hub;

const add = async (text) => {
  await post("/api/quotes", { text });
  return { message: "Quote saved", url: "#/quotes" };
};

Hub.feature("quotes", {
  pages: [{
    id: "quotes", title: "Quotes", icon: "spark", group: "tools",
    async render(el) {
      const { items } = await api("/api/quotes");
      el.innerHTML = `<div class="page-head"><h1>Quotes</h1></div>
        <section class="card card-pad">${items.map((q) => `<p>${esc(q.text)}
          <button class="btn small" data-del="${q.id}">Delete</button></p>`).join("") || "No quotes yet."}</section>`;
      el.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
        await api(`/api/quotes/${b.dataset.del}`, { method: "DELETE" });
        toast("Deleted");
        Hub.refresh();
      }));
    },
  }],
  widgets: [{
    id: "quotes.latest", title: "Latest quote", icon: "spark", size: "s",
    async render(el) {
      const { items } = await api("/api/quotes");
      el.innerHTML = `<div class="card-pad">${items.length ? esc(items[0].text) : "No quotes yet."}</div>`;
    },
  }],
  actions: [{ id: "quotes.new", title: "New quote", icon: "spark", keywords: "saying", run: () => Hub.capture({ type: "quotes" }) }],
  captures: [{ id: "quotes", label: "Quote", icon: "spark", prefixes: ["quote"], placeholder: "A line worth keeping", submit: add }],
});

import {element, messageTable} from "./tables.js";

const $ = id => document.getElementById(id);

async function load() {
  const response = await fetch("/api/messages" + location.search);
  if (!response.ok) throw Error();
  const data = await response.json();
  const {page, pages, size, total, snapshot, filter, order} = data;
  $("filter").value = filter;
  $("order").value = order;
  $("size").value = size;
  const query = new URLSearchParams({filter, order, size});
  $("refresh").href = "?" + query;
  const first = (page - 1) * size + 1;
  $("results").textContent = total ?
    first + "–" + Math.min(page * size, total) + " of " + total + " messages · Local time" :
    filter ? "No messages match this filter." : "No messages in the archive yet.";
  messageTable("archive", data.messages, data.now);

  query.set("snapshot", snapshot);
  function link(label, target) {
    const enabled = target >= 1 && target <= pages && target !== page;
    const node = element(enabled ? "a" : "span", label);
    if (enabled) {
      query.set("page", target);
      node.href = "?" + query;
    }
    return node;
  }
  for (const nav of document.querySelectorAll(".pages")) {
    if (pages > 1) nav.append(link("First", 1), link("Previous", page - 1),
      element("strong", "Page " + page + " of " + pages), link("Next", page + 1), link("Last", pages));
  }
}

load().catch(() => {
  $("results").textContent = "Messages unavailable. Refresh to try again.";
});

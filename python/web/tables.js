export function element(tag, content) {
  const node = document.createElement(tag);
  node.append(content ?? "—");
  return node;
}

export function table(id, headings, rows) {
  document.getElementById(id).replaceChildren(...[headings, ...rows].map((row,i) => {
    const tr = document.createElement("tr");
    tr.append(...row.map(cell => element(i ? "td" : "th",cell)));
    return tr;
  }));
}

function receivedTime(epoch, today) {
  const date = new Date(epoch * 1000);
  const clock = date.toTimeString().slice(0, 8);
  const label = date.toDateString() === today ? clock : date.toLocaleDateString() + "\n" + clock;
  const stamp = element("time", label);
  stamp.dateTime = date.toISOString();
  stamp.title = String(epoch) + " Unix seconds";
  return stamp;
}

export function messageTable(id, messages, now) {
  const today = new Date(now * 1000).toDateString();
  table(id, ["Received", "Message", "Rejection reason"],
    messages.map(r => [receivedTime(r.received, today), r.line, r.reason ?? ""]));
}

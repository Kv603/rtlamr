const sources = ["SCM", "HELD", "TED", "EMPORIA", "AVERAGE", "IDM", "NODATA"];

export function selectedSources(params) {
  const show = (params.get("show") ?? "").trim().toUpperCase();
  if (show === "NONE") return new Set();
  // URLSearchParams decodes a literal + as a space and %2B as a plus.
  const names = show.split(/[\s+]+/);
  const selected = sources.filter(name => names.includes(name));
  return new Set(selected.length ? selected : sources);
}

export function toggleSource(params, source) {
  const selected = selectedSources(params);
  if (!selected.delete(source)) selected.add(source);
  if (selected.size === sources.length) params.delete("show");
  else params.set("show", sources.filter(name => selected.has(name)).join(" ") || "none");
}

export function visibleSeries(data, selected) {
  return {
    live: data.live.filter(row => selected.has(row[3] === "held" ? "HELD" : "SCM")),
    ted: selected.has("TED") ? data.ted ?? [] : [],
    emporia: selected.has("EMPORIA") ? data.emporia ?? [] : [],
    averages: data.averages.filter(row => selected.has(row[3] === "idm" ? "IDM" : "AVERAGE")),
    missing: selected.has("NODATA") ? data.missing : []
  };
}

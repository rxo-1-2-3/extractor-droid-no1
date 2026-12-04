const JobView = {
  save(view, id) {
    try { sessionStorage.setItem("qs.job." + view, id); } catch {}
  },
  load(view) {
    try { return sessionStorage.getItem("qs.job." + view); } catch { return null; }
  },
  clear(view) {
    try { sessionStorage.removeItem("qs.job." + view); } catch {}
  },
  async active() {
    try {
      const response = await fetch("/api/jobs/active", {cache: "no-store"});
      return (await response.json()).job_id;
    } catch { return null; }
  },
  append(box, logs, offset) {
    if (!logs.length) return;
    const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
    box.append((offset ? "\n" : "") + logs.map(e => `[${e.t}] ${e.msg}`).join("\n"));
    if (nearBottom) box.scrollTop = box.scrollHeight;
  },
};

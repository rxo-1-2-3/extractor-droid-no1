function readLegacyStorage(key, fallback) {
  try { return JSON.parse(localStorage.getItem(key) || "null") ?? fallback; }
  catch { return fallback; }
}

function legacyJobSettings(settings) {
  if (settings.ui_migrated) return {};
  const old = readLegacyStorage("qs.cfg.v2", {});
  const names = {
    smin:"sleep_min", smax:"sleep_max", bevery:"bulk_every", bsleep:"bulk_sleep", waf:"waf_retry",
    fmt:"export_format", autodl:"auto_download", notify:"desktop_notify", jpxOptional:"jpx_optional",
    jqRefresh:"jquants_refresh_token", jqMail:"jquants_mailaddress", jqPass:"jquants_password",
    alphavantageApiKey:"alphavantage_api_key", fiboLiveSrc:"fibo_sources",
  };
  const numeric = new Set(["sleep_min", "sleep_max", "bulk_every", "bulk_sleep", "waf_retry", "massive_pages_max", "tvscan_limit"]);
  const patch = {};
  for (const [id, value] of Object.entries(old)) {
    const key = names[id] ?? id.replace(/[A-Z]/g, letter => "_" + letter.toLowerCase());
    if (!Object.hasOwn(settings, key) || value === "" || value === null) continue;
    const number = Number(value);
    if (!numeric.has(key)) patch[key] = value;
    else if (Number.isFinite(number) && number >= 0) patch[key] = key.startsWith("sleep_") ? Math.max(1.5, number) : Math.trunc(number);
  }
  try {
    const theme = localStorage.getItem("qs.theme");
    const palette = localStorage.getItem("qs.color.theme");
    const zoom = Number(localStorage.getItem("qs.zoom"));
    const width = Number(localStorage.getItem("wrapMax"));
    if (["light", "dark"].includes(theme)) patch.ui_theme = theme;
    if (["gold", "emerald", "crimson", "navy", "cyber"].includes(palette)) patch.ui_palette = palette;
    if (zoom > 0) patch.ui_font_size = Math.max(11, Math.min(22, Math.round(14 * zoom / 100)));
    if (width >= 900 && innerWidth > 900) patch.ui_width = Math.max(65, Math.min(100, Math.round(width / innerWidth * 100)));
  } catch {}
  return patch;
}

async function migrateLegacySettings(settings) {
  if (settings.ui_migrated) return null;
  const patch = legacyJobSettings(settings);
  if (!Object.keys(patch).length) return null;
  const res = await fetch("/api/settings/migrate", {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(patch),
  });
  const result = await res.json();
  if (!res.ok) throw new Error(result.error || "旧設定を移行できませんでした");
  const previous = readLegacyStorage("qs.cfg.v2", {});
  try {
    localStorage.setItem("qs.cfg.v2", JSON.stringify(Object.fromEntries(
      ["mode","tickers","from","to"].filter(key => Object.hasOwn(previous, key)).map(key => [key, previous[key]])
    )));
  } catch {}
  return result;
}

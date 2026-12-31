import { useState, useEffect } from "react";
import { atom, host, PANES_AREA, STATUSBAR_AREAS, useQuery, useValue } from "@hermes/plugin-sdk";
import { jsx } from "react/jsx-runtime";

const threshold = atom(20);
const valid = n => Number.isInteger(n) && n >= -1 && n <= 100;
const warning = {color: "var(--ui-warning, #ce8724)", fontWeight: 600};

const missing = atom(null);

// Only the durable ID matches the provider. Never put it in storage, query
// keys, CLI arguments or output. A late digest cannot select a previous chat.
async function lookupKey(id) {
  try {
    const bytes = new TextEncoder().encode("vibe-panel:" + id);
    const hash = await globalThis.crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(hash), b=>b.toString(16).padStart(2,"0")).join("");
  } catch { return null; }
}

function useConversation() {
  const stored = useValue(host.state.focusedStoredSessionId ?? missing);
  const id = typeof stored === "string" && stored.trim() ? stored : null;
  const [resolved, setResolved] = useState(null);
  useEffect(()=>{
    if (!id) return;
    let active = true;
    lookupKey(id).then(key=>{ if (active) setResolved({id,key}); });
    return ()=>{ active = false; };
  }, [id]);
  return !id ? null : resolved?.id === id ? resolved.key : undefined;
}

async function read(owner, limit, key) {
  const args = profile => ({argv: ["--profile", profile, "vibe-panel", "--threshold", String(limit)]});
  let result;
  if (!owner) throw Error("No profile");
  if (owner.connectionId) {
    const routes = (await host.profileRoutes()).filter(r =>
      r.connectionId === owner.connectionId && r.profile === owner.profile);
    if (routes.length !== 1 || !routes[0].targetProfile) throw Error("Profile unavailable");
    result = await host.requestProfile(routes[0], "cli.exec", args(routes[0].targetProfile), 15000);
  } else {
    result = await host.request("cli.exec", args(owner.profile || host.state.profile.get() || "default"));
  }
  if (result?.blocked || result?.code !== 0) throw Error("Companion unavailable");
  // cli.exec merges stdout and stderr. Never render its raw diagnostics.
  for (const line of result.output.split(/\r?\n/)) {
    try {
      const value = JSON.parse(line);
      if (value?.schema === "vibe-panel/1" && value.allowance && value.counts) {
        // Never cache the full index or substitute the profile's latest turn.
        const row = key && value.sessions?.[key];
        return {key, allowance:value.allowance, counts:row?.counts ?? {}, updated:row?.updated};
      }
    } catch { /* not the report */ }
  }
  throw Error("Missing report");
}

function useReport() {
  const owner = useValue(host.state.focusedSessionOwner ?? missing);
  const key = useConversation();
  const limit = useValue(threshold);
  const profile = useValue(host.state.profile ?? missing);
  const scope = owner && {connectionId: owner.connectionId, profile: owner.profile || (!owner.connectionId && profile)};
  const query = useQuery({
    queryKey: ["vibe-panel", scope?.connectionId, scope?.profile, limit, key],
    queryFn: () => read(scope, limit, key), enabled: !!scope && key !== undefined, retry: false,
    refetchInterval: 60000, staleTime: 30000,
  });
  const report = scope && key !== undefined && query.data?.key === key && !query.isError && !query.isPlaceholderData ? query.data : null;
  const a = report?.allowance;
  const elapsed = Math.max(0, (Date.now() - (query.dataUpdatedAt || Date.now())) / 1000);
  const windowStatus = w => {
    const reset = typeof w?.reset_at === "string" ? Date.parse(w.reset_at) : NaN;
    const fresh = w?.state === "fresh" && Number.isSafeInteger(w.age) && w.age >= 0 &&
      w.age + elapsed <= 900 && (w.reset_at == null || reset > Date.now()) &&
      Number.isFinite(w.remaining) && w.remaining >= 0 && w.remaining <= 100;
    const low = fresh && w.low === true && w.remaining <= limit;
    const text = fresh ? `${low ? "Low · " : ""}${w.remaining.toFixed(2)}% left · cached ${Math.floor(w.age+elapsed)}s ago`
      : !w || w.state === "unavailable" ? "Unavailable" : "Stale cache · warnings paused";
    const timing = fresh && Number.isFinite(reset) ? ` · resets ${new Date(reset).toLocaleString()}`
      : fresh && w === a.weekly && w.reset_at === null ? " · starts on next request" : "";
    return {low, text:text+timing};
  };
  return {query, report, limit, month:windowStatus(a), week:windowStatus(a?.weekly)};
}

function Chip() {
  const {report, month, week} = useReport();
  const c=report?.counts, used=c?.context_used, size=c?.context_size;
  const age=Date.now()/1000-report?.updated;
  const current=Number.isSafeInteger(report?.updated) && age>=0 && age<300;
  const info=[];
  if (week.low) info.push(`Vibe weekly low: ${report.allowance.weekly.remaining.toFixed(2)}% left`);
  if (month.low) info.push(`Vibe low: ${report.allowance.remaining.toFixed(2)}% left`);
  if (current && Number.isSafeInteger(used) && used>=0 && Number.isSafeInteger(size) && size>0)
    info.push(`Vibe chat: ${(100*used/size).toFixed(1)}% ctx`);
  if (current && c?.last_compacted===1) info.push("Vibe compacted");
  const title="Profile allowance · Vibe activity for this chat only" +
    (current && Number.isSafeInteger(used) && Number.isSafeInteger(size) ? ` · ${used} / ${size} active tokens` : "");
  return info.length ? jsx("span",{style:week.low || month.low ? warning:undefined,title,children:info.join(" · ")}) : null;
}

const fields = [
  ["Turns", "turns"], ["Errors", "errors"], ["Reuse incl. disk", "warm_hits"],
  ["Live reuses", "live_reuses"], ["Disk resumes", "disk_resumes"],
  ["Cold starts", "cold_starts"], ["Resume setup fallbacks", "resume_fallbacks"],
  ["ACP prompt attempts", "acp_prompts"], ["History messages skipped", "history_skipped"],
  ["Expired at delivery", "expired_reads"],
  ["Read batches", "parked_batches"], ["Reads delivered", "delivered_reads"],
  ["Context drops", "context_drops"],
  ["Hermes compactions", "hermes_compactions"], ["ACP compactions", "acp_compactions"],
  ["Usage reports", "usage_reports"], ["Reported tokens", "total_tokens"],
  ["Input", "input_tokens"], ["Output", "output_tokens"], ["Thought", "thought_tokens"],
  ["Cache read (tokens)", "cached_read_tokens"], ["Cache write (tokens)", "cached_write_tokens"],
];
function Pane({storage}) {
  const {query, report, limit, month, week} = useReport();
  const c = report?.counts || {};
  const count = key => Number.isSafeInteger(c[key]) && c[key] >= 0 ? c[key] : null;
  const avg = (ms, n) => count(n) && count(ms) != null ? `${Math.round(c[ms]/c[n])} ms` : "—";
  const metric = key => {
    const value = count(key);
    if (!key.endsWith("_tokens")) return value;
    const reports = count(key.replace(/_tokens$/, "_reports"));
    // Legacy snapshots cannot distinguish missing usage fields from zero.
    return reports || (reports == null && count("usage_reports") && value > 0) ? value : null;
  };
  const turns = count("turns"), hits = count("warm_hits");
  const used = count("context_used"), size = count("context_size");
  const output = count("rate_output_tokens"), elapsed = count("rate_elapsed_ms");
  const last = ["last_cold_starts", "last_live_reuses", "last_disk_resumes"].map(count);
  const failed = count("last_errors");
  const route = failed === 1 ? "Failed" : failed === 0 && last.every(n=>n===0 || n===1) &&
    last.filter(Boolean).length===1 ? ["Cold", "Warm", "Restored"][last.indexOf(1)] : null;
  const ms = key => count(key) == null ? null : `${count(key)} ms`;
  const duration = count("last_rate_elapsed_ms"), tokens = count("last_rate_output_tokens");
  const row = (label, value) => jsx("div", {
    style:{display:"flex",justifyContent:"space-between",gap:12,paddingBlock:3},
    children:[label, jsx("strong", {children:value ?? "—"}, "value")],
  },label);
  return jsx("section", {style:{height:"100%",overflow:"auto",padding:14,fontSize:13,fontVariantNumeric:"tabular-nums"},children:[
    jsx("strong", {children:"Vibe allowance"},"head"),
    report ? jsx("p", {style:month.low ? warning : {}, children:`Monthly · ${month.text}`},"month")
      : jsx("p", {children:query.isFetching ? "Reading local cache…" : "No profile or companion unavailable"},"status"),
    report && jsx("p", {style:week.low ? warning : {}, children:`Weekly · ${week.text}`},"week"),
    jsx("label", {children:["Warn at or below ",jsx("select", {
      value:limit, onChange:e=>{
        const n = Number(e.target.value);
        if (valid(n)) { threshold.set(n); storage.set("threshold", n); }
      }, children:Array.from({length:102}, (_, i)=>jsx("option", {value:i-1,children:i ? `${i-1}%` : "Off"},i)),
    },"threshold")]},"label"),
    jsx("p", {children:jsx("button", {disabled:query.isFetching, onClick:()=>query.refetch(), children:"Reread local files"})},"reload"),
    jsx("strong", {children:"Vibe activity · this chat"},"session"),
    jsx("p", {children:count("turns") ? (Number.isSafeInteger(report.updated) ? new Date(report.updated*1000).toLocaleString() : "Time unavailable") : "No matching conversation data available"},"stamp"),
    ...(turns && route ? [jsx("section", {style:{borderLeft:"3px solid currentColor",paddingInline:10,marginBlock:12},children:[
      jsx("strong", {children:`Last turn · ${route}${c.last_compacted===1 && !failed ? " · Compacted" : ""}`},"route"),
      row("First answer",failed ? null : ms("last_first_answer_ms")),
      row("Turn time",ms("last_latency_ms")),
      row("Output / provider time",!failed && duration && tokens!=null ? `${(1000*tokens/duration).toFixed(1)} tokens/s` : null),
      jsx("small",{children:"Completed provider turn. Rate includes startup and reasoning, not time waiting for approval."},"note"),
    ]},"latest")] : []),
    ...fields.map(([label,key])=>row(label,metric(key))),
    row("Mean turn",avg("latency_ms","turns")),row("Mean first chunk",avg("first_chunk_ms","first_chunks")),
    row("Mean setup",avg("setup_ms","setup_samples")),
    row("Mean first event",avg("first_event_ms","first_events")),
    row("Mean first answer",avg("first_answer_ms","first_answers")),
    row("Session reuse",turns && hits != null && hits <= turns ? `${(100*hits/turns).toFixed(1)}%` : null),
    row("Last prompt input", count("last_input_tokens")),
    row("ACP context",size && used != null ? `${used} / ${size} tokens (${(100*used/size).toFixed(1)}%)` : null),
    row("Output / turn time",elapsed && output != null ? `${(1000*output/elapsed).toFixed(1)} tokens/s` : null),
    jsx("p", {children:"Setup covers lease acquisition through prompt preparation or parked delivery. Reuse includes disk resumes. First chunk includes thoughts. Answer timing measures ACP text arrival. Output rate uses full turn time for reported output, not generation speed. Session totals, not billing. No provider refresh or spending controls."},"note"),
  ]});
}

export default {
  id:"vibe-panel", name:"Vibe diagnostics", defaultEnabled:true,
  register(ctx) {
    const saved = ctx.storage.get("threshold");
    threshold.set(valid(saved) ? saved : 20);
    ctx.register({id:"pane", area:PANES_AREA, title:"Vibe diagnostics",
      data:{placement:"right",width:"310px"}, render:()=>jsx(Pane,{storage:ctx.storage})});
    ctx.register({id:"warning", area:STATUSBAR_AREAS.right, order:126, render:()=>jsx(Chip,{})});
  },
};

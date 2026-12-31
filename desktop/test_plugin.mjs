// Offline SDK contract harness. Run with node desktop/test_plugin.mjs.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {webcrypto, createHash} from "node:crypto";
import vm from "node:vm";
const source = readFileSync(new URL("plugin.js", import.meta.url), "utf8");
const owner = {connectionId:"here", profile:"bot"};
let routes = [{...owner, targetProfile:"local"}];
let focus=owner, calls=0;
let request, query, data, payload, state, previous, cleanup;
const sid = "private-a";
const key = createHash("sha256").update("vibe-panel:" + sid).digest("hex");
const parts = {};
const sdk = {
  host: {
    state:{focusedSessionOwner:{get:()=>focus}, focusedStoredSessionId:sid, focusedSessionId:"runtime"}, profileRoutes:async()=>routes,
    requestProfile:async (...args)=>{
      calls++; request=args;
      return {code:0,output:"diagnostic\n"+JSON.stringify(payload)+"\n"};
    },
  },
  useState:init=>[state ?? init, value=>state=value],
  useEffect:(effect,deps)=>{
    if(deps.length>1) return void effect(); // exercise repeat effects without remounting
    const [id]=deps;
    if(previous!==id){cleanup?.();previous=id;cleanup=effect()}
  },
  queryClient:{cancelQueries:async()=>{}, setQueryData:(k,v)=>{
    if(JSON.stringify(k)===JSON.stringify(query.queryKey)) data=v;
  },invalidateQueries:async()=>{}},
  useQuery:opts=>{query=opts;return {data}}, useValue:x=>x?.get ? x.get() : x,
  atom:v=>({get:()=>v,set:n=>v=n}), PANES_AREA:"panes", STATUSBAR_AREAS:{right:"chip"},
  jsx:(type, props)=>typeof type==="function" ? type(props) : {type,...props},
};
const body = source.replace(/import[^;]+;/g, str=>str.replace("import", "const").replace(/from .+;/,"=sdk;"))
                   .replace("export default", "plugin =");
let now=Date.now();
const ctx={sdk,plugin:null,crypto:webcrypto,TextEncoder,Date:class extends Date {static now(){return now;}}};
vm.runInNewContext(body,ctx);
const storage=new Map([["threshold",10]]);
ctx.plugin.register({storage,register:p=>parts[p.area]=p});
assert.equal(ctx.plugin.id,"vibe-panel");
assert.equal(parts.panes.title,"Vibe diagnostics");
const row={counts:{turns:123,secret:"PRIVATE"}};
payload={schema:"vibe-panel/1",counts:{turns:77777},sessions:{[key]:row},allowance:{state:"fresh",age:12,low:true,remaining:5}};
async function refresh(){
  parts.panes.render();
  for(let n=0;!query.enabled && n<100;n++) {
    await new Promise(resolve=>setTimeout(resolve,1));
    parts.panes.render();
  }
  assert.ok(query.enabled);
  data=await query.queryFn();
  assert.ok(!JSON.stringify([query.queryKey,data,request]).includes(sid));
  assert.doesNotMatch(JSON.stringify(data),/77777/);
}
await refresh();
assert.match(JSON.stringify(parts.chip.render()),/5/);
assert.equal((await query.queryFn()).counts.turns,123);
assert.equal(request[1],"cli.exec");
assert.equal(request[2].argv.join(" "),"--profile local vibe-panel --threshold 10");
const pane=JSON.stringify(parts.panes.render());
assert.match(pane,/123/);
assert.doesNotMatch(pane,/PRIVATE/);
Object.assign(data.counts,{turns:4,warm_hits:3,parked_batches:1,delivered_reads:2,context_drops:1,last_compacted:1,last_input_tokens:357930,context_used:120000,context_size:400000});
Object.assign(data.counts,{setup_samples:4,setup_ms:508,live_reuses:2,disk_resumes:1,cold_starts:1,history_skipped:8899,acp_prompts:3});
assert.doesNotMatch(pane,/Last turn ·/);
Object.assign(data.counts,{last_cold_starts:0,last_live_reuses:1,last_disk_resumes:0,last_errors:0,
  last_first_answer_ms:0,last_latency_ms:413,last_rate_elapsed_ms:500,last_rate_output_tokens:10});
const latest=()=>JSON.stringify(parts.panes.render());
assert.match(latest(),/Last turn · Warm/);
assert.match(latest(),/20.0 tokens\/s/);
assert.match(latest(),/"0 ms"/);
Object.assign(data.counts,{last_live_reuses:0,last_disk_resumes:1});
assert.match(latest(),/Last turn · Restored/);
Object.assign(data.counts,{last_errors:1});
assert.match(latest(),/Last turn · Failed/);
assert.doesNotMatch(latest(),/20.0 tokens\/s/);
Object.assign(data.counts,{last_errors:0,last_disk_resumes:0,last_cold_starts:1});
assert.match(latest(),/Last turn · Cold/);
const detail=JSON.stringify(parts.panes.render());
assert.match(detail,/127 ms/);
assert.match(detail,/Live reuses/);
assert.match(detail,/Disk resumes/);
assert.match(detail,/8899/);
assert.match(detail,/ACP prompt attempts/);
assert.match(detail,/75.0%/);
assert.match(detail,/Read batches/);
assert.match(detail,/Reads delivered/);
assert.match(detail,/ACP context/);
assert.match(detail,/Last prompt input/);
assert.match(detail,/357930/);
assert.match(detail,/Context drops/);
data.updated = Math.floor(Date.now()/1000);
const both=JSON.stringify(parts.chip.render());
assert.match(both,/Vibe low/);
assert.match(both,/30.0%/);
assert.match(both,/compacted/);
data.counts.last_compacted=0;
assert.doesNotMatch(JSON.stringify(parts.chip.render()),/compacted/);
data.updated-=1000;
data.allowance.state="stale";
assert.equal(parts.chip.render(),null);
assert.match(JSON.stringify(parts.panes.render()),/stale/i);
const future = new Date(Date.now()+3600000).toISOString();
data.allowance.weekly={state:"fresh",age:1,remaining:2.5,low:true,reset_at:future};
assert.match(JSON.stringify(parts.chip.render()),/Vibe weekly low: 2.50%/);
const weeklyPane=JSON.stringify(parts.panes.render());
assert.match(weeklyPane,/Weekly/);
assert.ok(weeklyPane.includes(new Date(future).toLocaleString()));
data.allowance.weekly.reset_at=new Date(Date.now()-1000).toISOString();
assert.equal(parts.chip.render(),null);
data.allowance.weekly.reset_at=null;
assert.match(JSON.stringify(parts.panes.render()),/next request/i);
sdk.host.state.focusedStoredSessionId="private-b";
assert.doesNotMatch(JSON.stringify(parts.panes.render()),/357930/);
await refresh();
assert.deepEqual(Object.keys(data.counts),[]);
assert.doesNotMatch(JSON.stringify(parts.panes.render()),/357930|77777/);
delete sdk.host.state.focusedStoredSessionId;
await refresh();
assert.deepEqual(Object.keys(data.counts),[]);
sdk.host.state.focusedStoredSessionId=sid;
delete payload.sessions;
await refresh();
assert.deepEqual(Object.keys(data.counts),[]);
assert.equal(data.allowance.remaining,5);
routes.push(routes[0]);
await assert.rejects(query.queryFn());
routes.pop();
function controls(node=parts.panes.render()) {
  if(Array.isArray(node)) return node.flatMap(controls);
  if(!node || typeof node!=="object") return [];
  return [node,...controls(node.children ?? null)];
}
const select=name=>controls().find(n=>n["aria-label"]===name);
const change=value=>({target:{value}});
assert.equal(select("Prewarm"),undefined);
payload.settings={prewarm:{value:"1",source:"default"},picker:{value:"0",source:"env"},
  adaptive:{value:"0",source:"profile"},retire:{value:"1",source:"profile"},reads:{value:"0",source:"default"},
  PRIVATE:{value:"PRIVATE",source:"PRIVATE"}};
await refresh();
assert.ok(select("Prewarm"));
assert.equal(select("Prewarm").value,"default");
assert.equal(select("Picker warmup").disabled,true);
assert.doesNotMatch(latest(),/PRIVATE/);
const before=calls;
await select("Prewarm").onChange(change("auto"));
assert.equal(calls,before);
payload.settings.reads={value:"auto",source:"profile"};
const reads=select("Park reads");
const pending=reads.onChange(change("auto"));
assert.ok(select("Prewarm").disabled);
await reads.onChange(change("1"));
await pending;
assert.equal(calls,before+1);
assert.equal(request[2].argv.join(" "),"--profile local vibe-panel --threshold 10 --set-option reads auto");
assert.equal(select("Park reads").value,"auto");
payload.settings.reads={value:"0",source:"default"};
await select("Park reads").onChange(change("default"));
assert.equal(request[2].argv.slice(-3).join(" "),"--set-option reads default");
const stale=select("Prewarm");
focus={...owner,profile:"other"};
assert.equal(select("Prewarm"),undefined);
await stale.onChange(change("0"));
focus=owner;
routes[0].targetProfile="changed";
await select("Prewarm").onChange(change("0"));
assert.equal(calls,before+2);
assert.match(latest(),/could not/i);
routes[0].targetProfile="local";
const check=()=>controls().find(n=>n.children==="Check PyPI now");
const toggle=()=>controls().find(n=>n.type==="checkbox");
const tick=()=>new Promise(resolve=>setTimeout(resolve,10));
payload.runtime={pin:"3.2.10",latest:null,state:"unchecked",checked:null};
await refresh();
const idle=calls;
assert.ok(check());
assert.equal(toggle().checked,false);
latest();await tick();assert.equal(calls,idle);
payload.runtime={pin:"3.2.10",latest:"3.2.11",state:"newer",checked:1780000000};
await check().onClick();
assert.equal(request[2].argv.join(" "),"--profile local vibe-panel --threshold 10 --check-runtime");
assert.match(latest(),/3.2.11/);
assert.match(latest(),/compatibility not verified/i);
toggle().onChange({target:{checked:true}});
assert.equal(toggle().checked,true);
await tick();assert.equal(calls,idle+1);
payload.runtime.state="stale";
await refresh();
const staleCalls=calls;
latest();latest();await tick();latest();await tick();
assert.equal(calls,staleCalls+1);
now+=899999;
latest();await tick();assert.equal(calls,staleCalls+1);
now+=1;
latest();latest();await tick();assert.equal(calls,staleCalls+2);
payload.runtime.state="current";
await refresh();
const warmCalls=calls;
now+=86400000;
latest();await tick();assert.equal(calls,warmCalls);
payload.runtime.state="stale";
await refresh();
const expiredCalls=calls;
latest();await tick();assert.equal(calls,expiredCalls+1);
assert.equal(request[2].argv.at(-1),"--check-runtime");
assert.doesNotMatch(JSON.stringify([...storage]),/private-a|bot|local/);
focus={profile:"another"};
sdk.host.request=async(method,args)=>sdk.host.requestProfile(null,method,args);
await refresh();
assert.equal(toggle().checked,false);
assert.equal(request[2].argv.join(" "),"--profile another vibe-panel --threshold 10");
payload.runtime={pin:"3.2.10",latest:"PRIVATE",state:"newer",checked:null};
await check().onClick();
assert.doesNotMatch(latest(),/PRIVATE/);
delete payload.runtime;
await check().onClick();
assert.match(latest(),/could not/i);
assert.ok(check());
sdk.host.request=async()=>{throw Error("PRIVATE")};
await check().onClick();
assert.match(latest(),/could not/i);
assert.doesNotMatch(latest(),/PRIVATE/);
focus=null;
assert.equal(check(),undefined);
assert.equal(query.enabled,false);
console.log("Desktop contract passed");
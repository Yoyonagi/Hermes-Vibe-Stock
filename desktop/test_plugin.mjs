// Offline SDK contract harness. Run with node desktop/test_plugin.mjs.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";
const source = readFileSync(new URL("plugin.js", import.meta.url), "utf8");
const owner = {connectionId:"here", profile:"bot"};
let routes = [{...owner, targetProfile:"local"}];
let request, query, data;
const parts = {};
const sdk = {
  host: {
    state:{focusedSessionOwner:owner}, profileRoutes:async()=>routes,
    requestProfile:async (...args)=>{
      request=args;
      return {code:0,output:"diagnostic\n"+JSON.stringify(data)+"\n"};
    },
  },
  useQuery:opts=>{query=opts;return {data}}, useValue:x=>x?.get ? x.get() : x,
  atom:v=>({get:()=>v,set:n=>v=n}), PANES_AREA:"panes", STATUSBAR_AREAS:{right:"chip"},
  jsx:(type, props)=>typeof type==="function" ? type(props) : {type,...props},
};
const body = source.replace(/import[^;]+;/g, str=>str.replace("import", "const").replace(/from .+;/,"=sdk;"))
                   .replace("export default", "plugin =");
const ctx={sdk,plugin:null};
vm.runInNewContext(body,ctx);
ctx.plugin.register({storage:{get:()=>10},register:p=>parts[p.area]=p});
assert.equal(ctx.plugin.id,"vibe-panel");
assert.equal(parts.panes.title,"Vibe diagnostics");
data={schema:"vibe-panel/1",counts:{turns:123,secret:"PRIVATE"},allowance:{state:"fresh",age:12,low:true,remaining:5}};
assert.match(JSON.stringify(parts.chip.render()),/5/);
assert.equal((await query.queryFn()).counts.turns,123);
assert.equal(request[1],"cli.exec");
assert.equal(request[2].argv.join(" "),"--profile local vibe-panel --threshold 10");
const pane=JSON.stringify(parts.panes.render());
assert.match(pane,/123/);
assert.doesNotMatch(pane,/PRIVATE/);
data.allowance.state="stale";
assert.equal(parts.chip.render(),null);
assert.match(JSON.stringify(parts.panes.render()),/stale/i);
routes.push(routes[0]);
await assert.rejects(query.queryFn());
console.log("Desktop contract passed");

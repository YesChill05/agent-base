import {build} from "vite";
import {readFileSync,writeFileSync,readdirSync} from "node:fs";
import {resolve} from "node:path";
const result=await build({
 configFile:false,
 define:{"process.env.NODE_ENV": JSON.stringify("production")},
 plugins:[{
   name:"local-preview",
   transform(code,id){
    if(id.endsWith("/src/Chat.tsx"))return code.replace("./api","../preview/local.js").replaceAll("agent-session","agent-preview-current")
      .replace("服务已连接","本地预览 · 模拟回复").replace('"已连接"','"离线预览"')
      .replace("向助手提问，或继续之前的对话。","试试查询时间，或打开一条示例对话。");
   }
 }],
 build:{write:false,lib:{entry:resolve("preview/main.jsx"),name:"AgentPreview",formats:["iife"]}}
});
const js=[result].flat()[0].output.find(item=>item.type==="chunk").code;
const folder=".next/static/css";
const css=readdirSync(folder).filter(f=>f.endsWith(".css")).map(f=>readFileSync(folder+"/"+f,"utf8")).join("\n");
const html='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>agent基座 · 本地预览</title><style>'+css+'</style><body><div id="root"></div><script>'+js.replaceAll(/<\/script/gi,"<\\/script")+'</script></body></html>';
writeFileSync("../agent基座预览.html",html);

const key="agent-preview-history-v1";
const uuid=()=>crypto.randomUUID();
const samples=[
 ["如何使用对话助手？","你可以在这里体验 **agent基座** 的对话界面。\n\n- 输入文字并按 Enter 发送。\n- 回复过程中可随时停止，也可以重试。\n- 通过搜索框查找历史对话。\n\n这是离线预览，消息只保存在当前浏览器。"],
 ["帮我整理一份会议提纲","### 项目周会 · 30 分钟\n\n1. 回顾上周交付和用户反馈（5 分钟）\n2. 演示本周进展，讨论待解决的问题（15 分钟）\n3. 确认下一步任务、负责人和截止时间（10 分钟）"],
 ["展示 Markdown 和代码","### 读取当前时间\n\n使用浏览器内置的日期格式化方法。\n\n```js\nconst now = new Date();\nconsole.log(now.toLocaleTimeString('zh-CN'));\n```\n\n**提示**　浏览器默认使用设备时区。"]
];
const rows=JSON.parse(localStorage.getItem(key)||"null")??samples.map(([title,content],i)=>{
 const request_id=uuid();
 return {id:uuid(),title,updated_at:new Date(Date.now()-i*86400000).toISOString(),messages:[
 {id:uuid(),role:"user",status:"done",content:title,request_id},
 {id:uuid(),role:"assistant",status:"done",content,request_id}]};
});
const save=()=>localStorage.setItem(key,JSON.stringify(rows));
save();
const runs=new Set();
export const agentName=async()=>"support";
export const sessions=async()=>rows.map(({messages,...s})=>s);
export const create=async()=>{const id=uuid();rows.unshift({id,messages:[]});return {id}};
export const history=async id=>structuredClone(rows.find(r=>r.id===id).messages);
export const interrupt=async(id,rid)=>({interrupted:runs.delete(id+rid)});
export async function* reply(id,request_id,text){
 const row=rows.find(r=>r.id===id);
 rows.splice(rows.indexOf(row),1);rows.unshift(row);
 row.title ||= text.slice(0,48);
 row.updated_at=new Date().toISOString();
 const msg={id:uuid(),request_id,role:"assistant",content:"",status:"interrupted"};
 row.messages.push({id:uuid(),request_id,role:"user",content:text,status:"done"},msg);save();
 const output=/现在|几点|时间/.test(text)?
 "现在是 **"+new Date().toLocaleString("zh-CN",{timeZone:"Asia/Shanghai",hour12:false})+"**（上海时间）。\n\n当前时间由浏览器计算。你还可以试试输入「会议提纲」或「代码示例」。":
 /会议|提纲/.test(text)?samples[1][1]:/代码|markdown/i.test(text)?samples[2][1]:samples[0][1];
 runs.add(id+request_id);
 for(const chunk of output.match(/[^]{1,3}/gu)){
   await new Promise(resolve=>setTimeout(resolve,95));
   if(!runs.has(id+request_id)){save();yield {type:"interrupted"};return}
   msg.content+=chunk;yield {type:"delta",text:chunk};
 }
 runs.delete(id+request_id);msg.status="done";save();yield {type:"done",messageId:msg.id};
}

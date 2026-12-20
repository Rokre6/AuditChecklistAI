# -*- coding: utf-8 -*-
"""Web 前端页面（内嵌 HTML/CSS/JS，零前端构建依赖，VSCode 打开即可调试）。"""

INDEX_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>管理体系审核检查表辅助生成系统</title>
<style>
*{box-sizing:border-box}body{font-family:"Microsoft YaHei",sans-serif;background:#F5F7FA;color:#1F2937;margin:0}
header{background:#0056D2;color:#fff;padding:18px 28px}header h1{margin:0;font-size:20px}
header p{margin:6px 0 0;font-size:12px;color:#D6E4FF}
main{max-width:1080px;margin:20px auto;padding:0 18px}
.card{background:#fff;border-radius:8px;padding:18px;margin-bottom:16px;box-shadow:0 1px 3px rgba(0,0,0,.06)}
h2{font-size:16px;margin:0 0 12px;color:#0056D2}
.steps{display:flex;gap:8px;margin-bottom:16px}
.step{flex:1;background:#fff;border-radius:8px;padding:10px 14px;font-size:13px;color:#6B7280}
.step b{color:#0056D2;margin-right:6px}
label{font-size:13px;display:block;margin:8px 0 4px}
input,select,textarea,button{font-family:inherit;font-size:13px}
input[type=text],textarea,select{padding:8px;border:1px solid #D1D5DB;border-radius:6px;width:100%}
textarea{resize:vertical}button{background:#0056D2;color:#fff;border:0;border-radius:6px;padding:9px 16px;cursor:pointer}
button:disabled{background:#9CA3AF;cursor:not-allowed}button.ghost{background:#E8F0FE;color:#0056D2}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.row>*{flex:1}
.msg{font-size:13px;color:#6B7280;margin-left:10px}
table.grid{border-collapse:collapse;width:100%;font-size:12px;margin:10px 0}
table.grid th,table.grid td{border:1px solid #E5E7EB;padding:6px;vertical-align:top}
table.grid th{background:#E8F0FE;color:#0056D2}table.grid textarea{width:100%;border:1px solid #E5E7EB}
.badge{display:inline-block;background:#E8F0FE;color:#0056D2;border-radius:12px;padding:3px 10px;font-size:12px}
.tabs{display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap}
.pane{border-top:1px solid #E5E7EB;padding-top:10px}
.hint{font-size:12px;color:#6B7280;margin:6px 0}
#blankBox,#resultBox{display:none}pre{background:#F3F4F6;padding:10px;border-radius:6px;font-size:12px;overflow:auto}
.staging{margin-top:12px;border-top:1px dashed #E5E7EB;padding-top:10px}
.st-title{font-size:13px;color:#0056D2;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.st-title button{padding:4px 10px;font-size:12px}
.st-list{margin-top:8px;font-size:12px}
.st-row{display:flex;align-items:center;gap:8px;padding:6px 4px;border-bottom:1px solid #F3F4F6;flex-wrap:wrap}
.st-row .nm{flex:1;min-width:180px;word-break:break-all}
.st-row .meta{color:#9CA3AF;font-size:11px}
.st-row button{padding:3px 9px;font-size:11px}
.st-empty{color:#9CA3AF;font-size:12px;padding:6px 0}
</style></head><body>
<header><h1>管理体系审核检查表辅助生成系统</h1>
<p>基于大语言模型 · 审核员单一角色（邮箱注册 / 密码 / 验证码 / 找回账号）· 三步流程 · 零第三方依赖</p></header>
<main>
<div class="card"><h2>账号：审核员（邮箱注册登录）</h2>
<div class="tabs">
<button id="tabLogin" onclick="switchTab('login')">登录</button>
<button class="ghost" id="tabReg" onclick="switchTab('reg')">注册</button>
<button class="ghost" id="tabRec" onclick="switchTab('rec')">找回账号 / 重置密码</button></div>
<div class="pane" id="paneLogin">
<div class="row"><div><label>邮箱</label><input type="text" id="loginEmail" value="auditor@demo.local"></div>
<div><label>密码</label><input type="password" id="loginPwd" value="audit123"></div></div>
<div style="margin-top:10px"><button onclick="doLogin()">登录</button>
<button class="ghost" onclick="fillDemo()">填入演示账号</button>
<button class="ghost" onclick="doLogout()">退出登录</button></div></div>
<div class="pane" id="paneReg" style="display:none">
<label>邮箱</label><input type="text" id="regEmail" placeholder="name@example.com">
<label>显示名称</label><input type="text" id="regName" placeholder="审核员姓名">
<label>设置密码（至少 8 位，含字母和数字）</label><input type="password" id="regPwd">
<div class="row"><div><label>邮箱验证码</label><input type="text" id="regCode" placeholder="6 位数字"></div>
<div style="flex:0"><label>&nbsp;</label><button class="ghost" onclick="sendCode('register')">发送验证码</button></div></div>
<div style="margin-top:10px"><button onclick="doRegister()">注册并登录</button></div></div>
<div class="pane" id="paneRec" style="display:none">
<label>注册邮箱</label><input type="text" id="recEmail" placeholder="name@example.com">
<div class="row"><div><label>邮箱验证码</label><input type="text" id="recCode" placeholder="6 位数字"></div>
<div style="flex:0"><label>&nbsp;</label><button class="ghost" onclick="sendCode('recover')">发送验证码</button></div></div>
<div style="margin-top:10px"><button onclick="doRecover()">找回账号</button></div>
<div id="recInfo" class="hint"></div>
<label>设置新密码（找回后可直接重置）</label><input type="password" id="recPwd">
<div style="margin-top:10px"><button onclick="doReset()">重置密码</button></div></div>
<p class="hint" id="authMode"></p>
<span class="msg" id="loginMsg">未登录</span></div>
<div class="steps"><div class="step"><b>①</b>审核员上传标准与模板 → 生成并确认空白检查表</div>
<div class="step"><b>②</b>审核员选择体系文件夹 → 自动导入并提交</div>
<div class="step"><b>③</b>选模型 → 依据体系文件夹材料逐条生成 → 结果展示与导出</div></div>

<div class="card"><h2>① 审核员：上传管理体系标准与检查表模板</h2>
<label>项目名称</label><input type="text" id="pname" value="示例管理体系审核项目">
<label>管理体系标准（可直接粘贴文本，或上传 .md/.txt/.json/.csv/.pdf 文件；PDF 由服务端解析文本）</label>
<textarea id="standard" rows="3" placeholder="粘贴标准文本…"></textarea>
<input type="file" id="stdFile" accept=".md,.txt,.json,.csv,.pdf" style="margin-top:6px">
<label>检查表模板（.docx）</label><input type="file" id="tplFile" accept=".docx">
<div style="margin-top:10px"><button onclick="createAndBlank()">上传并生成空白检查表</button>
<span class="msg" id="s1msg"></span></div>
<div id="blankBox"></div>
<div class="staging"><div class="st-title">本步暂存文件 <span class="badge" id="st1count">0</span>
<button class="ghost" onclick="refreshStaging(1)">刷新</button>
<button class="ghost" onclick="clearStage(1)">清空本步</button></div>
<div class="st-list" id="st1list"><div class="st-empty">暂无暂存文件</div></div></div></div>

<div class="card"><h2>② 审核员：选择体系文件夹（导入体系材料）</h2>
<p style="font-size:12px;color:#6B7280;margin:0 0 10px">用同一个审核员账号操作：选择整个体系文件夹后自动导入并提交，不需要逐个上传文件；也可直接填本机文件夹路径，由服务端直接读取。支持 .md/.txt/.docx/.json/.csv/.pdf，其中 PDF 由服务端零依赖解析文本。</p>
<div class="row"><div style="flex:0"><button onclick="pickFolderBtn()">选择体系文件夹</button></div>
<div><span class="msg" id="folderInfo">未选择文件夹</span></div></div>
<input type="file" id="evFolderPick" webkitdirectory directory multiple style="display:none" onchange="pickFolder()">
<label>或输入本机体系文件夹路径（服务端直接读取，零上传）</label>
<div class="row"><div><input type="text" id="evFolder" value="examples/docs"></div>
<div style="flex:0"><button class="ghost" onclick="loadExample()">载入示例</button>
<button onclick="importFolder()">导入文件夹并提交</button></div></div>
<span class="msg" id="s2msg"></span>
<div class="staging"><div class="st-title">本步暂存文件 <span class="badge" id="st2count">0</span>
<button class="ghost" onclick="refreshStaging(2)">刷新</button>
<button class="ghost" onclick="clearStage(2)">清空本步</button></div>
<div class="st-list" id="st2list"><div class="st-empty">暂无暂存文件</div></div></div></div>

<div class="card"><h2>③ 选择模型并生成（依据第二步体系文件夹材料）</h2>
<label>大语言模型</label>
<select id="model"></select>
<p style="font-size:12px;color:#6B7280;margin:6px 0 10px" id="modelInfo"></p>
<button onclick="generate()">依据材料自动生成检查表</button><span class="msg" id="s3msg"></span>
<div id="resultBox"></div>
<div class="staging"><div class="st-title">本步暂存文件 <span class="badge" id="st3count">0</span>
<button class="ghost" onclick="refreshStaging(3)">刷新</button>
<button class="ghost" onclick="clearStage(3)">清空本步</button></div>
<div class="st-list" id="st3list"><div class="st-empty">暂无暂存文件</div></div></div></div>
</main>
<script>
let token="", pid="";
async function api(path, body){const r=await fetch(path,body?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{});
 const j=await r.json();if(!r.ok||j.error)throw new Error(j.error||("HTTP "+r.status));return j;}
function b64(file){return new Promise((res,rej)=>{const f=new FileReader();f.onload=()=>res(f.result.split(",")[1]);f.onerror=rej;f.readAsDataURL(file);});}
async function text(file){return await file.text();}
function show(id,msg){document.getElementById(id).textContent=msg;}
function esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');}
function fmtSize(n){return n<1024?n+'B':(n<1048576?(n/1024).toFixed(1)+'KB':(n/1048576).toFixed(1)+'MB');}
async function refreshStaging(step){
 const box=document.getElementById('st'+step+'list');
 if(!pid){box.innerHTML="<div class='st-empty'>请先在第①步创建项目</div>";return;}
 try{const j=await api('/api/staging?project_id='+encodeURIComponent(pid)+'&step='+step+'&token='+encodeURIComponent(token));
 document.getElementById('st'+step+'count').textContent=j.total;
 box.innerHTML=j.files.length?j.files.map(f=>
  "<div class='st-row'><span class='nm'>"+esc(f.name)+"</span><span class='meta'>"+
  fmtSize(f.size)+' · '+esc(f.binding||'无绑定')+' · '+esc(f.created_at||'')+(f.exists?'':' · 文件已丢失')+
  "</span><button class='ghost' data-id='"+f.id+"'>删除</button></div>").join('')
  :"<div class='st-empty'>暂无暂存文件</div>";
 box.querySelectorAll('button[data-id]').forEach(b=>b.onclick=()=>delStage(b.dataset.id,step));
 }catch(e){box.innerHTML="<div class='st-empty'>"+esc(e.message)+"</div>";}
}
async function delStage(id,step){
 try{await api('/api/staging/delete',{token:token,project_id:pid,file_id:id});
 await refreshStaging(step);show('s'+step+'msg','已删除该暂存文件');}
 catch(e){show('s'+step+'msg','删除失败：'+e.message);}
}
async function clearStage(step){
 try{const j=await api('/api/staging/clear',{token:token,project_id:pid,step:step});
 await refreshStaging(step);show('s'+step+'msg','已清空本步暂存文件 '+j.removed+' 个');}
 catch(e){show('s'+step+'msg','清空失败：'+e.message);}
}
function refreshAllStaging(){for(const i of [1,2,3])refreshStaging(i);}
function switchTab(t){
 const map={login:"paneLogin",reg:"paneReg",rec:"paneRec"};
 for(const k in map){document.getElementById(map[k]).style.display=(k===t)?"block":"none";
  document.getElementById("tab"+k.charAt(0).toUpperCase()+k.slice(1)).className=(k===t)?"":"ghost";}}
function setToken(j){token=j.token;show("loginMsg","已登录："+j.display_name+"（"+j.email+"）");}
function fillDemo(){document.getElementById("loginEmail").value="auditor@demo.local";
 document.getElementById("loginPwd").value="audit123";show("loginMsg","已填入演示账号，点「登录」即可");}
async function authMode(){try{const j=await api("/api/auth/mode");
 document.getElementById("authMode").textContent=(j.mode==="smtp")?
  "邮件通道：SMTP 真实发送（验证码请查收邮箱）":
  "邮件通道：演示模式（未配置 SMTP，验证码会直接显示在页面上）；演示账号 "+j.demo_account.email+" / "+j.demo_account.password;
 }catch(e){document.getElementById("authMode").textContent=e.message;}}
async function doLogin(){try{const j=await api("/api/login",{email:document.getElementById("loginEmail").value,password:document.getElementById("loginPwd").value});
 setToken(j);}catch(e){show("loginMsg","登录失败："+e.message);}}
async function doLogout(){if(token){try{await api("/api/auth/logout",{token:token});}catch(e){}}
 token="";show("loginMsg","已退出登录");}
async function sendCode(purpose){
 try{const email=(purpose==="register")?document.getElementById("regEmail").value:document.getElementById("recEmail").value;
 const j=await api("/api/auth/send-code",{email:email,purpose:purpose});
 if(j.dev_code){document.getElementById(purpose==="register"?"regCode":"recCode").value=j.dev_code;
  show("loginMsg","演示验证码 "+j.dev_code+" 已自动填入（"+j.message+"）");}
 else show("loginMsg",j.message);
 }catch(e){show("loginMsg","发送失败："+e.message);}}
async function doRegister(){try{
 const j=await api("/api/auth/register",{email:document.getElementById("regEmail").value,
  password:document.getElementById("regPwd").value,display_name:document.getElementById("regName").value,
  code:document.getElementById("regCode").value});
 setToken(j);show("loginMsg","注册成功，已自动登录："+j.email);
 }catch(e){show("loginMsg","注册失败："+e.message);}}
async function doRecover(){try{
 const j=await api("/api/auth/recover",{email:document.getElementById("recEmail").value,code:document.getElementById("recCode").value});
 const a=j.account;document.getElementById("recInfo").innerHTML="找回成功：账号 "+a.email+" ｜ 名称 "+a.display_name+
  " ｜ 注册时间 "+(a.created_at||"-")+" ｜ 最近登录 "+(a.last_login||"-")+"。可继续在下方设置新密码。";
 show("loginMsg","账号已找回");}catch(e){show("loginMsg","找回失败："+e.message);}}
async function doReset(){try{
 const j=await api("/api/auth/reset",{email:document.getElementById("recEmail").value,
  code:document.getElementById("recCode").value,password:document.getElementById("recPwd").value});
 show("loginMsg","密码已重置，请用新密码登录");switchTab("login");
 }catch(e){show("loginMsg","重置失败："+e.message);}}
authMode();
async function createAndBlank(){
 try{ const sf=document.getElementById("stdFile").files[0],tf=document.getElementById("tplFile").files[0];
 if(!tf)throw new Error("请选择检查表模板 .docx");
 if(sf&&!/\\.(md|txt|json|csv|pdf)$/i.test(sf.name))throw new Error("标准文件请选 .md/.txt/.json/.csv/.pdf 格式");
 const isPdf=sf&&/\\.pdf$/i.test(sf.name);
 const payload={token:token,name:document.getElementById("pname").value,
  template_name:tf.name,template_b64:await b64(tf),
  standard_name:sf?sf.name:"管理体系标准.txt"};
 if(isPdf){payload.standard_pdf_b64=await b64(sf);payload.standard_pdf_name=sf.name;}
 else payload.standard_text=sf?(await text(sf)):document.getElementById("standard").value;
 const j=await api("/api/projects",payload);
 pid=j.project_id;document.getElementById("blankBox").style.display="block";
 document.getElementById("blankBox").innerHTML=j.blank_html;
 show("s1msg","项目 "+pid+" 已创建，共 "+j.total+" 条条款"+
  (isPdf?"；已从 PDF 提取标准文本 "+j.standard_chars+" 字符":""));
 refreshAllStaging();
 }catch(e){show("s1msg","失败："+e.message);}}
async function confirmBlank(pidArg){
 try{const rows=[...document.querySelectorAll("#blankBox table.grid tbody tr")].map(tr=>({
  code:tr.dataset.code,enabled:tr.querySelector(".en").checked,requirement:tr.querySelector(".req").value}));
 const j=await api("/api/step1/confirm",{token:token,project_id:pidArg||pid,adjustments:rows});
 show("s1msg","已确认，启用 "+j.enabled+" 条条款");document.getElementById("confirmMsg").textContent="✓ 已确认";
 }catch(e){document.getElementById("confirmMsg").textContent="失败："+e.message;}}
function pickFolderBtn(){document.getElementById("evFolderPick").click();}
function loadExample(){document.getElementById("evFolder").value="examples/docs";
 show("s2msg","已填入示例路径，点「导入文件夹并提交」即可");}
async function pickFolder(){
 try{const fs=[...document.getElementById("evFolderPick").files];
 if(!fs.length)throw new Error("请选择体系文件夹");
 const folder=fs[0].webkitRelativePath.split("/")[0];
 const files=[];
 for(const f of fs){if(!f.name.startsWith("~$")&&/\\.(md|txt|json|csv|docx|pdf)$/i.test(f.name))
   files.push({name:f.webkitRelativePath,base64:await b64(f)});}
 if(!files.length)throw new Error("所选文件夹内没有可读取的体系文件");
 document.getElementById("folderInfo").textContent="已选文件夹："+folder+"（"+files.length+" 个文件）";
 show("s2msg","正在导入 "+folder+" …");
 const j=await api("/api/step2/evidence",{token:token,project_id:pid,files:files});
 await api("/api/step2/submit",{token:token,project_id:pid});
 show("s2msg","已导入 "+folder+"："+j.added+" 份（制度 "+j.systems+" / 记录 "+j.records+"），已提交");
 refreshStaging(2);
 }catch(e){show("s2msg","失败："+e.message);}}
async function importFolder(){
 try{const folder=document.getElementById("evFolder").value.trim();
 const j=await api("/api/step2/folder",{token:token,project_id:pid,folder:folder});
 show("s2msg","已从 "+folder+" 导入 "+j.added+" 份（制度 "+j.systems+" / 记录 "+j.records+"），已提交");
 refreshStaging(2);
 }catch(e){show("s2msg","失败："+e.message);}}
async function loadModels(){
 try{const j=await api("/api/models");
 const sel=document.getElementById("model");
 sel.innerHTML=j.models.map(m=>"<option value='"+esc(m.id)+"'>"+
  (m.recommended?"★ ":"")+esc(m.name)+"（"+esc(m.id)+"）"+
  (m.configured?"":" · 未配置密钥，将自动降级")+"</option>").join("");
 sel.value=j.default;
 document.getElementById("modelInfo").textContent=j.endpoint_configured?
  ("已配置密钥；默认端点：阿里云百炼 OpenAI 兼容（"+j.api_url+"）。"+
   "下拉 ★ 项即百炼推荐模型（"+(j.recommended||[]).join(" / ")+"），名称与端点真实名一致；"+
   "所选远端模型依据第二步材料生成，失败自动降级。"):
  "未配置 AUDIT_LLM_API_KEY（或 DASHSCOPE_API_KEY）：选远端模型会走降级链路，离线规则引擎仍可完整复现。默认端点为阿里云百炼。";
 }catch(e){document.getElementById("modelInfo").textContent="模型目录加载失败："+e.message;}}
async function generate(){try{
 const model=document.getElementById("model").value;
 const j=await api("/api/step3/generate",{token:token,project_id:pid,model:model});
 const st=await api("/api/project?id="+encodeURIComponent(pid));
 const mats=st.materials.map(m=>m.name+"["+m.kind+"]").join("、");
 const deg=j.degradations.length?("<p style='font-size:12px;color:#B45309'>降级原因（"+j.degradations.length+" 条）："+
  j.degradations.slice(0,2).map(d=>d.clause+" "+d.reason).join("；")+"</p>"):"";
 const box=document.getElementById("resultBox");box.style.display="block";
 box.innerHTML="<p><span class='badge'>生成 "+j.stats.total+" 条 · "+
  (j.validation.passed?"校验通过":"校验 "+j.validation.stats.hard+" 项硬错误")+"</span> "+
  "所选模型："+j.model+" ｜ 实际提供方："+j.provider+
  " ｜ 离线 "+j.stats.offline+" 条 ｜ 降级 "+j.stats.fallback+" 条</p>"+
  "<p style='font-size:12px'>本次依据材料 "+j.materials.count+" 份（指纹 "+j.materials.fingerprint+
  "），说明与材料原文平均重合度 "+(j.validation.stats.material_grounding*100).toFixed(0)+"%。<br>"+
  "<span style='color:#6B7280'>材料清单："+mats+"</span></p>"+deg+
  "<div class='row'><a href='/api/download/html?id="+pid+"' target='_blank'><button>查看结果展示页</button></a>"+
  "<a href='/api/download/docx?id="+pid+"'><button>下载已填写 .docx</button></a>"+
  "<a href='/api/download/report?id="+pid+"'><button>查看校验报告</button></a></div>";
 show("s3msg","结果已生成于 "+j.outdir);
 refreshStaging(3);
 }catch(e){show("s3msg","失败："+e.message);}}
loadModels();
</script></body></html>"""

import {sample, showGraph, graphActive} from './graph.js';
const $=id=>document.getElementById(id);
const apiBase=new URL('./api/v1/',location.href);
const homeURL=new URL('./',location.href);
if(homeURL.origin==='https://opc.wensli.cn' && homeURL.pathname==='/agent-dispatch/'){
  homeURL.pathname='/dispatch/';
}
const pages=['workspace','tools','manual','tc68'];
let activePage='',chosen='',runs=[],listOffset=0,listCount=0,requestVersion=0,listRequest=0,polling=false;
let current=null,ticketRun='',ticket='',sampleChosen=false,trial=null,trialRun=null,trialExample=null;
const paths={
  run:id=>'runs/'+encodeURIComponent(id),
  events:id=>'runs/'+encodeURIComponent(id)+'/events',
  tickets:id=>'runs/'+encodeURIComponent(id)+'/tickets'
};
async function api(path,{method='GET',token,body}={}){
  const headers={Accept:'application/json'};
  if(token)headers.Authorization='Bearer '+token;
  if(body!==undefined)headers['Content-Type']='application/json';
  const res=await fetch(new URL(path,apiBase),{method,headers,body:body===undefined?undefined:JSON.stringify(body),cache:'no-store',credentials:'omit',referrerPolicy:'no-referrer'});
  if(!res.ok){const err=new Error('HTTP '+res.status);err.status=res.status;throw err;}
  if(!res.headers.get('content-type')?.includes('json'))throw new Error('缺少服务端响应');
  return res.json();
}
function explain(err){
  if(err.status===401||err.status===403)return '授权无效，请从原项目重新打开。';
  if(err.status===404)return '任务不存在或读票已过期，请从原项目重新打开。';
  if(err.status===429)return '试用配额暂满，请稍后再试。';
  return '暂时无法读取服务，请稍后重试。';
}
function notify(text){
  $('toast').textContent=text;clearTimeout(notify.timer);
  notify.timer=setTimeout(()=>{$('toast').textContent='';},3000);
}
function selectButtons(){
  const group=$('tasks');group.replaceChildren();
  const add=(run,isSample=false)=>{
    const b=document.createElement('button');
    b.textContent=isSample?'TC68 花型生成 · 合成样例':run.title;b.title=b.textContent;
    b.setAttribute('aria-pressed',String(chosen===run.id));
    b.onclick=()=>{
      if(isSample){sampleChosen=true;if(location.hash!=='#workspace')location.hash='workspace';else selectSample();}
      else if(location.hash!=='#run/'+run.id)location.hash='run/'+run.id;
      else loadRun(run.id);
    };
    group.append(b);
  };
  if(current && !runs.some(r=>r.id===current.run.id))add(current.run);
  runs.forEach(r=>add(r));add(sample.run,true);
  if(runs.length<listCount){const more=document.createElement('button');more.textContent='更多公开任务 →';more.onclick=()=>loadList(true);group.append(more);}
}
function selectSample(){
  requestVersion++;current=null;chosen='sample';showGraph(sample,true);selectButtons();
}
function clearGraph(title){
  current=null;showGraph({run:{title},events:[]});selectButtons();
}
async function loadList(append=false){
  const version=++listRequest;
  const offset=append?listOffset:0;
  try{
    const target=append?20:Math.max(20,listOffset);
    const listing={items:[],count:0};
    do{
      const page=await api('public/runs?limit='+Math.min(100,target-listing.items.length)+'&offset='+(offset+listing.items.length));
      if(version!==listRequest||activePage!=='workspace')return;
      listing.items.push(...page.items);listing.count=page.count;
      if(!page.items.length)break;
    }while(listing.items.length<target&&offset+listing.items.length<listing.count);
    if(version!==listRequest||activePage!=='workspace')return;
    runs=append?[...new Map([...runs,...listing.items].map(r=>[r.id,r])).values()]:listing.items;
    listOffset=offset+listing.items.length;listCount=listing.count;
    selectButtons();
    if(!location.hash.startsWith('#run/')&&!sampleChosen&&runs[0]&&(!chosen||chosen==='sample'))await loadRun(runs[0].id);
    else if(!location.hash.startsWith('#run/')&&(!chosen||chosen==='sample')){
      if(chosen!=='sample')selectSample();
      $('network').textContent=listing.count?'':'当前没有公开任务。下方展示 TC68 合成样例。';
    }
  }catch(err){
    if(version!==listRequest||activePage!=='workspace')return;
    if(!chosen&&!location.hash.startsWith('#run/'))selectSample();
    $('network').textContent='公开任务列表暂时无法读取。合成样例可正常回放。';
  }
}
async function loadRun(id,incremental=false){
  const version=++requestVersion;
  const old=incremental&&current?.run.id===id?current:null;
  if(!old){chosen=id;clearGraph('正在读取任务');}
  try{
    let cursor=old?.cursor||0, entries=old?[...old.events]:[], snapshot;
    do {
      snapshot=await api(paths.run(id)+'?after='+cursor,{token:ticketRun===id?ticket:null});
      if(version!==requestVersion||activePage!=='workspace')return;
      if(snapshot.hasMore&&snapshot.cursor<=cursor)throw new Error('无效游标');
      entries.push(...snapshot.events);cursor=snapshot.cursor;
    }while(snapshot.hasMore);
    current={run:snapshot.run,events:entries,cursor};chosen=id;
    if(!old||!old.events.length||old.cursor!==cursor||old.run.status!==snapshot.run.status)showGraph(current,false,!!old);
    $('network').textContent='';selectButtons();
  }catch(err){
    if(version!==requestVersion||activePage!=='workspace')return;
    if(!old||[401,403,404].includes(err.status)){clearGraph('任务暂不可查看');}
    $('network').textContent=explain(err);
  }
}
async function refresh(){
  if(polling || activePage!=='workspace')return;
  polling=true;
  const wanted=chosen, isRun=!!wanted&&wanted!=='sample';
  try{
    await Promise.all([loadList(),isRun?loadRun(wanted,true):Promise.resolve()]);
  }finally{polling=false;}
}
function route(){
  const raw=location.hash.slice(1), [target,query]=raw.split('?');
  const linked=target?.startsWith('run/');
  const page=pages.includes(target)?target:'workspace';
  const id=linked?target.slice(4):'';
  const provided=new URLSearchParams(query||'').get('ticket');
  if(provided&&id){ticketRun=id;ticket=provided;history.replaceState(null,'','#run/'+encodeURIComponent(id));}
  activePage=page;
  pages.forEach(p=>{$(p).hidden=p!==page;});
  document.querySelectorAll('nav a').forEach(a=>{
    if(a.getAttribute('href')==='#'+page)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');
  });
  graphActive(page==='workspace');document.title=({workspace:'调度现场',tools:'接入方法及工具',manual:'开发手册',tc68:'TC68 项目实践'})[page]+' · 智能体调度台';
  if(page==='workspace'){
    $('network').textContent='';
    if(id){loadRun(id);loadList();}
    else{selectSample();loadList();}
  }else requestVersion++;
  window.scrollTo({top:0,behavior:'instant'});
}
$('refresh').onclick=refresh;
window.addEventListener('hashchange',route);
setInterval(()=>{if(!document.hidden)refresh();},8000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
async function copy(value){
  try{await navigator.clipboard.writeText(value);notify('已复制');return true;}
  catch{
    const field=document.createElement('textarea');field.value=value;field.setAttribute('aria-label','待复制文本');
    document.body.append(field);field.select();const ok=document.execCommand('copy');field.remove();
    notify(ok?'已复制':'复制失败，请检查浏览器剪贴板权限');return ok;
  }
}
$('cli-code').textContent='export DISPATCH_BASE_URL="'+homeURL.href+'"\nread -rs DISPATCH_PROJECT_TOKEN\nexport DISPATCH_PROJECT_TOKEN\npython3 example.py';
$('copy-cli').onclick=()=>copy($('cli-code').textContent);
const status=text=>{$('trial-status').textContent=text;};
$('trial-create').onclick=async()=>{
  const btn=$('trial-create');btn.disabled=true;status('正在创建独立试用项目…');
  try{
    trial=await api('trials',{method:'POST',body:{}});
    $('trial-meta').className='pair';
    for(const [name,value] of [['项目',trial.projectId],['到期时间',new Date(trial.expiresAt).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})+' 北京']]){
      const row=document.createElement('div'),dt=document.createElement('dt'),dd=document.createElement('dd');
      dt.textContent=name;dd.textContent=value;row.append(dt,dd);$('trial-meta').append(row);
    }
    btn.hidden=true;$('trial-space').hidden=false;status('试用项目已创建。');
  }catch(err){status(explain(err));btn.disabled=false;}
};
$('copy-key').onclick=()=>{if(trial)copy(trial.token);};
function examplePayload(){
  const events=[
    ['run','workflow','running','调度台联调开始'],
    ['client','tool','running','浏览器测试客户端开始写入'],
    ['client','tool','succeeded','测试客户端收到事件服务回执'],
    ['run','workflow','succeeded','示例上报流程完成']
  ];
  return {request:{externalId:'trial-'+Date.now(),title:'接入验证 · 浏览器试用'},events:events.map(([stepId,actorKind,state,label],i)=>({
    eventId:'trial-event-'+(i+1),stepId,...(stepId==='run'?{}:{parentStepId:'run'}),actorKind,state,label,sourceSequence:i+1
  }))};
}
$('trial-run').onclick=async()=>{
  if(!trial)return;
  const btn=$('trial-run');btn.disabled=true;status('正在写入项目专属示例回执…');
  try{
    trialExample??=examplePayload();
    const opts=body=>({method:'POST',token:trial.token,body});
    const created=await api('runs',opts(trialExample.request));trialRun=created.run?.id||created.id;
    for(const e of trialExample.events){
      e.occurredAt??=new Date().toISOString();
      await api(paths.events(trialRun),opts(e));
    }
    $('ticket-actions').hidden=false;btn.textContent='示例回执已写入';$('trial-open').href='#run/'+trialRun;
    status('4 条测试回执已写入。可查看图谱，或生成 10 分钟只读链接。');
  }catch(err){status(explain(err));btn.disabled=false;}
};
async function getTicket(){
  const result=await api(paths.tickets(trialRun),{method:'POST',token:trial.token,body:{}});
  return result.token;
}
$('trial-open').onclick=async e=>{
  e.preventDefault();try{ticket=await getTicket();ticketRun=trialRun;location.hash='run/'+trialRun;}catch(err){status(explain(err));}
};
$('copy-ticket').onclick=async()=>{
  try{const temp=await getTicket();const url=new URL(homeURL);url.hash='run/'+trialRun+'?ticket='+encodeURIComponent(temp);await copy(url.href);}catch(err){status(explain(err));}
};
route();

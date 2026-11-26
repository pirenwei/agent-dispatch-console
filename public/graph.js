const kinds = {
  agent: ['智能体', '✧', '#7eead5'], model: ['模型', '◇', '#b193ff'],
  tool: ['工具', '⌘', '#84bdff'], human: ['人工', '◉', '#f7bc77'],
  workflow: ['工作流', '✣', '#72e8d1'], system: ['系统', '▣', '#8ab7c9']
};
export const states = {queued:'排队中',running:'执行中',waiting:'等待中',succeeded:'已完成',failed:'失败',unknown:'待核对'};
const sampleSteps = [
  ['run', null, 'workflow', '设计任务', '创建花型设计任务', 'running'],
  ['brief', 'run', 'agent', '设计智能体', '拆解设计需求', 'running'],
  ['palette', 'brief', 'tool', '配色工具', '返回配色方案', 'succeeded'],
  ['model', 'brief', 'model', '花型生成', '模型渠道受理生成', 'running'],
  ['model', 'brief', 'model', '花型生成', '等待渠道返回花型', 'waiting'],
  ['model', 'brief', 'model', '花型生成', '生成花型预览', 'succeeded'],
  ['review', 'model', 'human', '样稿确认', '确认候选样稿', 'succeeded'],
  ['archive', 'review', 'system', '结果归档', '保存设计结果', 'succeeded'],
  ['brief', 'run', 'agent', '设计智能体', '设计任务交回主流程', 'succeeded'],
  ['run', null, 'workflow', '设计任务', '花型设计流程完成', 'succeeded']
];
export const sample = {
  run:{id:'sample',title:'TC68 花型生成',status:'succeeded'}, events:sampleSteps.map(([stepId,parentStepId,actorKind,nodeName,label,state],i)=>({
    stepId,parentStepId,actorKind,nodeName,label,state,cursor:i+1,sourceSequence:i+1,attempt:1,eventId:'sample-'+i,
    occurredAt:new Date(Date.UTC(2026,10,22,6,30,i*5)).toISOString()
  }))
};
const $ = id => document.getElementById(id);
const pretty = (t, full=false) => {
  const date = new Date(t);
  if (Number.isNaN(date.getTime())) return '—';
  return new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',hour12:false,...(full?{month:'2-digit',day:'2-digit'}:{}),hour:'2-digit',minute:'2-digit',second:'2-digit'}).format(date);
};
function el(tag, cls, value) {
  const n = document.createElement(tag);
  if (cls) n.className=cls;
  if (value != null) n.textContent=value;
  return n;
}
function pair(container,key,value){
  const row=el('div'); row.append(el('dt','',key),el('dd','',value)); container.append(row);
}
let data={run:{title:''},events:[]}, publicSample=true, index=0, selected='', playing=0, graphNodes=[], active=true;
let animation=0, start=0;
const reduced=matchMedia('(prefers-reduced-motion: reduce)');
function stop(){ clearInterval(playing); playing=0; $('play').textContent='▷ 回放'; }
function frame(number){index=number; render();}
$('play').onclick=()=>{
  if(playing){stop();return;}
  if(index>=data.events.length)frame(1);
  playing=setInterval(()=>{if(index>=data.events.length){stop();return;}frame(index+1);},950);
  $('play').textContent='Ⅱ 暂停';
};
$('scrub').oninput=e=>{stop();frame(Number(e.target.value));};
$('latest').onclick=()=>{stop();frame(data.events.length);};
export function showGraph(next, example=false, follow=false) {
  const keep = follow && data.run.id===next.run.id && (playing || index<data.events.length);
  if(!follow || data.run.id!==next.run.id){stop();selected='';}
  data=next; publicSample=example;
  index=keep?Math.min(index,next.events.length):next.events.length;
  render();
}
export function graphActive(value){
  active=value;
  if(!value)stop();
  draw();
}
function stateMap(entries){
  const out=new Map();
  for(const e of entries){
    const old=out.get(e.stepId);
    if(!old || Number(e.attempt)>Number(old.attempt) || (Number(e.attempt)===Number(old.attempt) && e.sourceSequence>=old.sourceSequence))out.set(e.stepId,e);
  }
  return out;
}
function positions(list){
  const center=list.find(e=>!e.parentStepId&&e.actorKind==='workflow') || list.find(e=>!e.parentStepId) || list[0];
  const others=list.filter(e=>e!==center);
  const crowded=others.length>8;
  if(crowded){
    const cols=Math.max(3,Math.floor($('stage').clientWidth/128));
    const rows=Math.ceil(list.length/cols);
    $('stage').style.height=Math.max(340,rows*92)+'px';
    return list.map((e,i)=>({e,x:((i%cols)+.5)/cols,y:(Math.floor(i/cols)+.5)/rows,root:e===center}));
  }
  $('stage').style.height='';
  if(!center)return [];
  const fixed={2:[[-.85,-.26],[.85,.26]],3:[[-.83,-.45],[.86,-.4],[.14,.95]],4:[[-.85,-.52],[.82,-.52],[.84,.56],[-.83,.56]],5:[[-.85,-.52],[.82,-.52],[.89,.49],[0,.94],[-.88,.49]]};
  return [{e:center,x:.5,y:.46,root:true},...others.map((e,i)=>{
    const a=-(Math.PI*.82)+i*(Math.PI*2/others.length);
    const [u,v]=fixed[others.length]?.[i]??[Math.cos(a),Math.sin(a)];
    return {e,x:.5+.395*u,y:.46+.365*v,root:false};
  })];
}
function render(){
  const entries=data.events.slice(0,index), current=stateMap(entries), latest=entries.at(-1);
  const slots=positions([...stateMap(data.events).values()]);
  graphNodes=slots.filter(n=>current.has(n.e.stepId)).map(n=>({...n,e:current.get(n.e.stepId)}));
  if(!current.has(selected))selected=latest?.stepId||'';
  $('run-title').textContent=data.run.title;
  const runState=(index===data.events.length?data.run.status:current.get('run')?.state);
  $('run-status').textContent=states[runState]||'';
  $('run-source').textContent=publicSample?'合成回放':(data.run.id?'项目回执':'等待读取');
  $('run-source').classList.toggle('real',!publicSample&&Boolean(data.run.id));
  $('emptygraph').hidden=!!graphNodes.length;
  $('nodes').replaceChildren(...graphNodes.map(({e,x,y,root})=>{
    const [kind,glyph,color]=kinds[e.actorKind]||kinds.system;
    const btn=el('button','node'+(root?' root':''));
    btn.style.left=x*100+'%';btn.style.top=y*100+'%';btn.style.setProperty('--node-color',color);
    btn.setAttribute('aria-pressed',String(e.stepId===selected));btn.title=e.label+' · '+kind+' · '+(states[e.state]||e.state);
    btn.append(el('span','orb',glyph),el('span','nlabel',e.nodeName||e.label||kind));
    btn.onclick=()=>{selected=e.stepId;render();$('nodes').querySelector('[aria-pressed=true]')?.focus({preventScroll:true});};
    return btn;
  }));
  const detail=$('details');detail.replaceChildren();
  const node=current.get(selected);
  if(node){
    const dl=el('dl','record');
    pair(dl,'执行者',(kinds[node.actorKind]||kinds.system)[0]);pair(dl,'尝试次数',node.attempt??1);pair(dl,'来源序号',node.sourceSequence);
    pair(dl,'反馈时间',pretty(node.occurredAt,true)+' 北京');pair(dl,'回执数',entries.filter(e=>e.stepId===selected).length);
    detail.append(el('span','state',states[node.state]||node.state),el('h3','',node.nodeName||node.label),el('p','',node.nodeName?node.label:'当前展示此步骤最近的源端反馈。'),dl);
  }else detail.append(el('p','','收到回执后，可以点选图中的节点查看执行反馈。'));
  const list=$('events');
  const visibleEntries=entries.slice(-120).reverse();
  list.replaceChildren(...visibleEntries.map(e=>{
    const btn=el('button','event'+(e.stepId===selected?' active':''));
    btn.append(el('time','',pretty(e.occurredAt)),el('span','ekind',(kinds[e.actorKind]||kinds.system)[0]),el('span','',e.label),el('small','',states[e.state]||e.state));
    btn.onclick=()=>{stop();selected=e.stepId;frame(data.events.indexOf(e)+1);};return btn;
  }));
  $('total').textContent=entries.length>120?'最近 120 / '+entries.length+' 条':entries.length+' 条回执';
  $('frame').textContent=index+' / '+data.events.length;
  $('scrub').max=data.events.length||1;$('scrub').min=data.events.length?1:0;$('scrub').value=index;
  $('scrub').disabled=!data.events.length;$('play').disabled=data.events.length<2;$('latest').disabled=!data.events.length;
  draw();
}
function paint(now){
  const canvas=$('wires'),w=canvas.clientWidth,h=canvas.clientHeight;
  if(!w||!h)return;
  const ctx=canvas.getContext('2d'),dpr=Math.min(window.devicePixelRatio||1,2);
  if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);}
  ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);
  const cx=w*.5,cy=h*.46,r=Math.min(w*.19,h*.34,132),phase=reduced.matches?0:now/22000;
  const sphere=(lat,lon)=>{
    const x=Math.cos(lat)*Math.cos(lon+phase),y=Math.sin(lat),z=Math.cos(lat)*Math.sin(lon+phase);
    return [cx+(x*.96+y*.27)*r,cy+(y*.85-x*.18-z*.22)*r,z];
  };
  if(graphNodes.length<=9&&graphNodes.length){
    const glow=ctx.createRadialGradient(cx,cy,4,cx,cy,r*1.48);glow.addColorStop(0,'#56ebc321');glow.addColorStop(.64,'#41b7c022');glow.addColorStop(1,'transparent');
    ctx.fillStyle=glow;ctx.fillRect(cx-r*1.5,cy-r*1.5,r*3,r*3);
    for(let lat=-76;lat<=76;lat+=8){
      for(let lon=0;lon<360;lon+=6){
        const [x,y,z]=sphere(lat*Math.PI/180,lon*Math.PI/180);
        ctx.fillStyle='rgba(97,224,207,'+(.09+(z+1)*.19)+')';ctx.fillRect(x,y,1.3,1.3);
      }
    }
    ctx.strokeStyle='#69dcd02b';ctx.lineWidth=1;
    for(let lat=-60;lat<=60;lat+=30){ctx.beginPath();for(let l=0;l<=360;l+=5){const [x,y]=sphere(lat*Math.PI/180,l*Math.PI/180);if(l===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);}ctx.stroke();}
  }
  const byId=new Map(graphNodes.map(n=>[n.e.stepId,n]));
  for(const n of graphNodes){
    const p=byId.get(n.e.parentStepId);if(!p||p===n)continue;
    const x1=p.x*w,y1=p.y*h-7,x2=n.x*w,y2=n.y*h-7, mx=(x1+x2)/2,my=(y1+y2)/2-20;
    const highlighted=n.e.stepId===selected||p.e.stepId===selected;
    ctx.strokeStyle=highlighted?'#66c6bca8':'#50899c75';ctx.lineWidth=highlighted?1.6:1;
    ctx.beginPath();ctx.moveTo(x1,y1);ctx.quadraticCurveTo(mx,my,x2,y2);ctx.stroke();
    const k=.64,m=1-k,ax=m*m*x1+2*m*k*mx+k*k*x2,ay=m*m*y1+2*m*k*my+k*k*y2;
    const angle=Math.atan2(m*(my-y1)+k*(y2-my),m*(mx-x1)+k*(x2-mx));
    ctx.save();ctx.translate(ax,ay);ctx.rotate(angle);ctx.beginPath();ctx.moveTo(-4,-2.5);ctx.lineTo(0,0);ctx.lineTo(-4,2.5);
    ctx.strokeStyle=highlighted?'#90ded5':'#568f9d';ctx.stroke();ctx.restore();
    if(!reduced.matches && (playing||['running','waiting'].includes(n.e.state)) && n.e.state!=='waiting'){
      const t=((now/2300+(n.y*2))%1),u=1-t;
      ctx.fillStyle='#98ffe5';ctx.beginPath();ctx.arc(u*u*x1+2*u*t*mx+t*t*x2,u*u*y1+2*u*t*my+t*t*y2,2.3,0,2*Math.PI);ctx.fill();
    }
  }
}
function draw(){
  cancelAnimationFrame(animation);
  if(!active||document.hidden)return;
  function animate(now){
    if(document.hidden||!active)return;
    if(now-start>=55||reduced.matches){paint(now);start=now;}
    if(!reduced.matches)animation=requestAnimationFrame(animate);
  }
  paint(performance.now());
  if(!reduced.matches)animation=requestAnimationFrame(animate);
}
new ResizeObserver(draw).observe($('stage'));
document.addEventListener('visibilitychange',draw);reduced.addEventListener('change',draw);

const token=new URLSearchParams(location.search).get('t')||'';
const $=s=>document.querySelector(s);
const el=(tag,props={},...kids)=>{const e=Object.assign(document.createElement(tag),props);e.append(...kids);return e};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const CLOSED='设置程序已经关闭，请重新双击「网页设置.bat」';
const PRESET=['#eeeeee','#d62c28','#ff7a18','#fad028','#1eb254','#18a0a8','#2f6bea','#803cc8','#d05cff','#ff5fa8'];
const LAMPS=[];for(let r=9;r;r--)for(let c=1;c<10;c++)LAMPS.push(r*10+c); // 左上到右下，和控制台的顺序一致
const LUT=Array.from({length:128},(_,v)=>255*(v/127)**(1/1.8));            // 灯的亮度值 -> 屏幕亮度
let S,keys,sel=94,tab='edit',group,family,who='codex',when='idle',history=[],acts={},frames={};
let savedText='',dirty=false,saving=false,saveTimer;
let live=null,link='wait',lastHit=null,note=null,noteTimer,lookHold=0;    // live：设备此刻的真实灯光
let play=!/lp_motion=0/.test(document.cookie);
const px=new Uint8ClampedArray(81*4).fill(255);let device,aura,background;

async function api(path,body){
  let r;
  try{r=await fetch('/api/'+path,{method:body?'POST':'GET',headers:{'X-Token':token},body:body&&JSON.stringify(body)})}catch{throw Error(CLOSED)}
  const d=await r.json();
  if(!r.ok)throw Error(d.error||'出错了');
  return d;
}

// ---- 状态 ----
const APP={codex:'Codex',claude:'Claude',antigravity:'Antigravity'};
function say(t,c='ok'){note=t&&{t,c};clearTimeout(noteTimer);if(c==='ok')noteTimer=setTimeout(()=>say(''),2600);status()}
function status(){
  const[t,c]=note?[note.t,note.c]:live?[`与设备实时同步 · 正在控制 ${APP[live.app]||live.app}`,'live']
    :[{wait:'正在连接…',pad:'Launchpad 没有连接，现在显示的是预览',stuck:'Launchpad 卡住了：请双击「修复灯板.bat」，按里面的提示做',off:'控制台没有运行，现在显示的是预览',dead:CLOSED}[link],['dead','stuck'].includes(link)?'bad':link==='wait'?'':'warn'];
  const s=$('#status');if(s.lastChild.textContent!==t)s.lastChild.textContent=t;s.className=c;
}

// ---- 灯光：设备在线就照搬真实灯光，否则按设置模拟 ----
let abort;
async function listen(){
  for(;;){
    while(document.hidden)await new Promise(r=>document.addEventListener('visibilitychange',r,{once:true}));
    abort=new AbortController();
    try{
      const r=await fetch('/api/lights',{headers:{'X-Token':token},signal:abort.signal});if(!r.ok)throw Error();
      const rd=r.body.getReader(),dec=new TextDecoder();let buf='';
      for(;;){const{done,value}=await rd.read();if(done)break;
        buf+=dec.decode(value,{stream:true});const a=buf.split('\n');buf=a.pop();if(a.length)take(JSON.parse(a.at(-1)))}
      link='off';
    }catch{link=document.hidden?'wait':'dead'}
    live=null;status();if(link!=='wait')await wait(1000);
  }
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)abort?.abort()});
function take(d){
  link=d.off?'off':d.stuck?'stuck':'pad';live=d.on?d:null;
  if(live){
    const k=(d.b/127)**.45;
    for(let i=0;i<81;i++)for(let j=0;j<3;j++)px[i*4+j]=LUT[parseInt(d.hex.substr(i*6+j*2,2),16)&127]*k;
    paint();
  }
  if(d.hit){if(lastHit!==null&&d.hit[0]!==lastHit)flash(d.hit[1]);lastHit=d.hit[0]}
  if(d.wall&&performance.now()>lookHold){ // 在设备上换了壁纸、亮度
    const now={wallpaper:d.wall,split:d.split,board:!!d.board,apps:d.apps,states:d.states||S.look.states,speed:d.speed,brightness:d.b},was=S.look.split;
    if(Object.keys(now).some(k=>JSON.stringify(now[k])!==JSON.stringify(S.look[k]))){Object.assign(S.look,now);was===now.split?markWalls():drawWalls()}}
  markNow();status();
}
function paint(){device?.(px);aura?.(px)}
function simulate(){
  const f=picture(who,tab==='walls'?when:'idle');
  LAMPS.forEach((n,at)=>{
    const v=keys[n],r=at/9|0,c=at%9;let h='000000',cell=-1;
    if(n===99)h='6e4a30';else if(v.action==='wall'||follows(v.action)){if(f&&r>1&&c<8)cell=((r-2)*8+c)*3}
    else if(v.action.startsWith('session'))h='55515f';else if(v.color)h=v.color.slice(1);
    for(let j=0;j<3;j++)px[at*4+j]=cell<0?parseInt(h.substr(j*2,2),16):f[cell+j];
  });
  paint();
}
function flash(n){const k=$(`[data-n="${n}"]`);if(!k)return;k.classList.remove('hit');void k.offsetWidth;k.classList.add('hit');setTimeout(()=>k.classList.remove('hit'),600)}

// ---- 按键 ----
const follows=action=>action.startsWith('app:')||['overview','sys_voice','force_send'].includes(action); // 平时跟随壁纸、按下才呼吸的键
const logo=action=>{ // 这些键用标志表示；没有标志时返回 undefined
  const svg=follows(action)&&LOGOS[action.replace('app:','')];
  return svg?el('img',{className:'logo',src:'data:image/svg+xml,'+encodeURIComponent(svg),alt:'',draggable:false}):undefined};
const nameOf=k=>k.label||acts[k.action].name;
const where=n=>{const r=n/10|0,c=n%10;return r===9?`顶部第 ${c} 个`:c===9?`右侧第 ${9-r} 个`:`第 ${9-r} 行第 ${c} 列`};
function change(fn){const old=JSON.stringify(keys);fn();if(JSON.stringify(keys)===old)return;history.push(old);if(history.length>100)history.shift();refresh();touch()}
function refresh(){drawBoard();drawEdit()}
function touch(slow){ // 改完自动保存
  dirty=JSON.stringify(keys)!==savedText;$('#undo').disabled=!history.length;clearTimeout(saveTimer);
  if(dirty)saveTimer=setTimeout(save,slow?900:200);
}
async function save(){
  if(saving)return touch();
  const bad=Object.values(keys).find(k=>acts[k.action].value&&!k.value.trim());
  if(bad)return say(`「${nameOf(bad)}」还没有填内容，填好后自动保存`,'warn');
  const text=JSON.stringify(keys);saving=true;
  try{const d=await api('keys',keys);savedText=text;say(d.running?'已保存，马上生效':'已保存，启动控制台后生效')}
  catch(e){say('没有保存：'+e.message,'bad')}
  saving=false;dirty=JSON.stringify(keys)!==savedText;
}
function drawBoard(){
  const b=$('#board');
  if(!b.children.length)LAMPS.forEach((n,i)=>{
    const k=el('button',{className:'k'+(n>90?' top':n%10===9?' side':'')},el('span'));k.dataset.n=n;b.append(k);
    k.style.left=(GRID.x+i%9*GRID.p)*100+'%';k.style.top=(GRID.y+(i/9|0)*GRID.p)*100+'%';
    if(n===99){k.disabled=true;k.title='状态灯：汇总所有会话的状态';return}
    k.draggable=true;
    k.onclick=()=>{sel=n;group=null;flash(n);show('edit');refresh()};
    k.ondragstart=e=>e.dataTransfer.setData('text/plain',n);
    k.ondragover=e=>{e.preventDefault();k.classList.add('over')};
    k.ondragleave=()=>k.classList.remove('over');
    k.ondrop=e=>{e.preventDefault();k.classList.remove('over');const m=+e.dataTransfer.getData('text/plain');
      if(keys[m]&&m!==n)change(()=>{[keys[m],keys[n]]=[keys[n],keys[m]];sel=n;group=null})};
  });
  for(const k of b.children){
    const n=+k.dataset.n,v=keys[n];if(!v)continue;
    k.classList.toggle('sel',n===sel);k.title=k.ariaLabel=where(n)+'：'+nameOf(v)+'\n拖到别的键上可以互换';
    const pic=logo(v.action);k.firstChild.replaceChildren(...pic?[pic,v.label]:[['wall','none'].includes(v.action)?'':nameOf(v)]);
  }
  const has=new Set(Object.values(keys).map(k=>k.action)),miss=[['approve','批准'],['deny','拒绝'],['send','发送']].filter(x=>!has.has(x[0])).map(x=>x[1]);
  $('#warn').textContent=miss.length?`现在没有「${miss.join('」「')}」键。`+(miss[0]==='发送'?'':'审批仍可以在屏幕提示窗里用鼠标点。'):'';
}
function drawEdit(){
  const box=$('#edit'),v=keys[sel],a=acts[v.action],before=JSON.stringify(keys),plain=['wall','none'].includes(v.action);box.replaceChildren();
  const soft=()=>{if(history.at(-1)!==before)history.push(before);drawBoard();touch(true)}; // 打字时不重画编辑区，避免丢失光标
  const nm=el('input',{id:'name',value:v.label,placeholder:a.name,maxLength:12,readOnly:plain,ariaLabel:'显示名字',title:plain?'':'点这里可以改显示的名字',autocomplete:'off',spellcheck:false});
  nm.oninput=()=>{v.label=nm.value.trim();soft()};
  box.append(nm,el('p',{className:'tip',textContent:where(sel)+' · '+a.tip}));
  if(a.value){
    const area=v.action==='text',f=el(area?'textarea':'input',{value:v.value,id:'value',autocomplete:'off',spellcheck:false});if(area)f.rows=3;
    f.placeholder={text:'要填入的文字，例如：检查一下刚才的改动',open:'网址，或文件、程序的完整路径'}[v.action]||'点这里，直接按下快捷键（也可以手写 ctrl+n）';
    f.oninput=()=>{v.value=f.value;soft()};
    if(v.action.startsWith('shortcut'))f.onkeydown=e=>{
      if(e.key==='Tab'&&!e.ctrlKey&&!e.altKey)return;
      const c=combo(e);if(!c)return;e.preventDefault();f.value=v.value=c;soft()};
    box.append(f);
  }
  if(!v.action.startsWith('session')&&!v.action.startsWith('app:')&&!plain){
    const row=el('div',{className:'row'}),set=c=>change(()=>v.color=c);
    row.append(el('button',{className:'sw none'+(v.color?'':' on'),title:'不亮灯',ariaLabel:'不亮灯',onclick:()=>set(null)}));
    for(const c of PRESET)row.append(el('button',{className:'sw'+(v.color===c?' on':''),title:c,ariaLabel:'颜色 '+c,style:'background:'+c,onclick:()=>set(c)}));
    const p=el('input',{type:'color',value:v.color||'#803cc8',title:'自选颜色',ariaLabel:'自选颜色'});p.onchange=()=>set(p.value);row.append(p);box.append(row);
  }
  group??=S.groups.findIndex(([,items])=>items.some(x=>x.id===v.action));
  const seg=el('div',{className:'row seg'}),row=el('div',{className:'row acts'});
  S.groups.forEach(([g],i)=>seg.append(el('button',{textContent:g,className:i===group?'on':'',onclick:()=>{group=i;drawEdit()}})));
  for(const x of S.groups[group][1])row.append(el('button',{title:x.tip,className:x.id===v.action?'on':'',onclick:()=>{if(x.id===v.action)return;
    change(()=>keys[sel]={action:x.id,value:'',label:'',color:x.color});$('#value')?.focus()}},...[logo(x.id),x.name].filter(Boolean)));
  box.append(seg,row);
}
function combo(e){
  const c=e.code;let k='';
  if(/^Key[A-Z]$/.test(c))k=c[3].toLowerCase();else if(/^Digit\d$/.test(c))k=c[5];else if(/^F\d+$/.test(c))k=c.toLowerCase();
  else k={Enter:'enter',NumpadEnter:'enter',Escape:'esc',Tab:'tab',Space:'space',Backspace:'backspace',Delete:'delete',Insert:'insert',Home:'home',End:'end',PageUp:'pageup',PageDown:'pagedown',ArrowUp:'up',ArrowDown:'down',ArrowLeft:'left',ArrowRight:'right',Backquote:'`',Minus:'-',Equal:'=',BracketLeft:'[',BracketRight:']',Backslash:'\\',Semicolon:';',Quote:"'",Comma:',',Period:'.',Slash:'/'}[c]||'';
  return k&&[e.ctrlKey&&'ctrl',e.shiftKey&&'shift',e.altKey&&'alt',e.metaKey&&'win',k].filter(Boolean).join('+');
}

// ---- 壁纸 ----
const ownWall=(app,s)=>S.look.split&&S.look.states[app]?.[s];                                       // 和 wallpaper.py 的 own_wall 一致
const wallOf=(app,s)=>ownWall(app,s)||S.look.split&&S.look.apps[app]||S.look.wallpaper;            // 和 wallpaper.py 的 wall_of 一致
const TIPS={idle:'没有会话在干活时显示。',work:'有会话正在干活时显示。',done:'做完后至少显示 8 秒，你切过去看了才变回平时。',
  wait:'等你批准时显示，默认是橙色闪。危险命令总是红色。',error:'会话出错时显示，你切过去看了才变回平时。'};
const wallName=id=>S.walls.find(w=>w.id===id).name;
function pickWall(w){
  if(!S.look.split)return look({wallpaper:w.id},`壁纸已换成「${w.name}」`);
  if(when!=='idle')return setStates({...S.look.states[who],[when]:w.id},`${APP[who]}「${S.when[when]}」时显示「${w.name}」`);
  look({wallpaper:w.id,app:who},`${APP[who]} 的壁纸已换成「${w.name}」`+(live&&live.app!==who?`，切到 ${APP[who]} 时显示`:''));
}
const mineOf=(app,s)=>s==='idle'?wallOf(app):ownWall(app,s)||(s==='wait'?'flash':undefined);  // 这一格现在选的是哪款；空的表示和平时一样
const suited=app=>Object.entries(S.sets[app]).every(([s,w])=>mineOf(app,s)===w);
const setStates=(states,msg)=>look({app:who,states},msg); // 设备会把新选的先显示几秒
async function setSplit(on){if(on===S.look.split)return;if(on&&live)who=live.app;family=null;when='idle';
  await look({split:on},on?'现在每个软件用自己的壁纸':'现在所有软件用同一款壁纸');drawWalls()}
function setBoard(on){if(on===S.look.board)return;S.look.board=on;markMode();look({board:on},on?'灯板现在显示三家总览':'灯板现在显示壁纸')}
function markMode(){for(const b of document.querySelectorAll('#mode button'))b.classList.toggle('on',!!b.value===S.look.board);$('#behind').hidden=!S.look.board;$('#board').classList.toggle('sum',S.look.board)}
async function look(body,msg){
  lookHold=performance.now()+1500;
  try{const d=await api('look',body);S.look=d.look;markWalls();if(msg)say(msg)}catch(e){say(e.message,'bad');markWalls()}
}
function drawWalls(){
  const box=$('#walls'),seg=el('div',{className:'row seg'}),cards=el('div',{className:'cards'});box.replaceChildren();
  const at=S.look.split?mineOf(who,when):wallOf(who);family??=at?S.walls.find(w=>w.id===at).family:APP[who]; // 打开现在选中的那款所在的分类
  const way=(on,name)=>el('button',{textContent:name,className:on===S.look.split?'on':'',onclick:()=>setSplit(on)});
  box.append(el('div',{className:'two'},way(false,'统一壁纸'),way(true,'每个软件不同')),
    el('p',{id:'behind',className:'tip',textContent:'灯板正显示三家总览。这里选的壁纸，换回「动态壁纸」后才看得到。'}));
  if(S.look.split)box.append(el('div',{className:'who'},...Object.keys(APP).map(a=>{
    const b=el('button',{title:`给 ${APP[a]} 选壁纸`,onclick:()=>{who=a;if(!S.states[a].includes(when))when='idle';family=null;drawWalls()}},logo('app:'+a)||'',el('span',{textContent:APP[a]}),el('small'));b.dataset.app=a;return b})),
    el('div',{className:'when'},...['idle',...S.states[who]].map(s=>{
      const b=el('button',{title:TIPS[s],onclick:()=>{when=s;family=null;drawWalls()}},el('canvas',{width:80,height:70}),el('b',{textContent:S.when[s]||'平时'}),el('small'));b.dataset.when=s;return b})),
    el('div',{className:'line'},el('p',{className:'tip',textContent:TIPS[when]}),
      el('button',{id:'same',textContent:when==='idle'?'全部同平时':'同平时',title:when==='idle'?'各个状态都不再单独用壁纸':'这个状态不再单独用壁纸',
        onclick:()=>{const{[when]:_,...rest}=S.look.states[who];setStates(when==='idle'?{}:rest,`${APP[who]} ${when==='idle'?'各个状态都':`「${S.when[when]}」`}和平时一样了`)}}),
      el('button',{id:'suit',textContent:'整套配套',title:`${APP[who]} 平时和每个状态都换成同一个主题的一套`,onclick:()=>{
        const{idle,...states}=S.sets[who];look({app:who,wallpaper:idle,states},`${APP[who]} 换成了配套的一整套`+(live?'，灯板上正在依次显示':''))}})));
  for(const f of new Set(S.walls.map(w=>w.family)))seg.append(el('button',{className:f===family?'on':'',onclick:()=>{family=f;drawWalls()}},...[logo('app:'+f.toLowerCase()),f].filter(Boolean)));
  const slider=(name,key,min,max,step,show)=>{
    const r=el('input',{type:'range',min,max,step,value:S.look[key],id:key,ariaLabel:name}),t=el('span',{id:key+'Text'});let last=0;
    r.show=()=>{t.textContent=show(+r.value);r.style.setProperty('--v',(r.value-min)/(max-min)*100+'%')};
    r.oninput=()=>{S.look[key]=+r.value;lookHold=performance.now()+1500;r.show();if(performance.now()-last>250){last=performance.now();look({[key]:+r.value})}};
    r.onchange=()=>look({[key]:+r.value});
    box.append(el('label',{className:'sl'},name,r,t));
  };
  box.append(seg);
  for(const w of S.walls){w.cv=w.ck=w.card=null;if(w.family!==family)continue;
    w.cv=el('canvas',{width:160,height:140,title:'换成「'+w.name+'」'});w.ck=el('input',{type:'checkbox',title:'按「上一个 / 下一个壁纸」时会不会轮到它'});
    w.cv.onclick=()=>pickWall(w);
    w.ck.onchange=()=>look({enabled:S.walls.filter(x=>x===w?w.ck.checked:S.look.enabled.includes(x.id)).map(x=>x.id)},w.ck.checked?`「${w.name}」会参与轮换`:`「${w.name}」不再参与轮换`);
    w.card=el('div',{className:'w'},w.cv,el('label',{},w.name,w.ck));w.card.dataset.id=w.id;cards.append(w.card)}
  box.append(cards,el('p',{className:'tip',style:'margin-top:12px',textContent:'打勾的会在按「上一个 / 下一个壁纸」时轮到。'}));
  slider('亮度','brightness',5,127,1,v=>Math.round(v/1.27)+'%');slider('速度','speed',.25,3,.25,v=>v+' 倍');
  markWalls();
}
function markWalls(){
  const mine=S.look.split?mineOf(who,when):wallOf(who);
  for(const w of S.walls)if(w.card){w.card.classList.toggle('on',w.id===mine);w.ck.checked=S.look.enabled.includes(w.id)}
  for(const b of document.querySelectorAll('.who button')){b.classList.toggle('on',b.dataset.app===who);b.lastChild.textContent=wallName(wallOf(b.dataset.app))}
  for(const b of document.querySelectorAll('.when button')){const s=b.dataset.when,own=mineOf(who,s);
    b.classList.toggle('on',s===when);b.classList.toggle('same',!own);b.lastChild.textContent=own?wallName(own):'同平时'}
  if($('#same')){$('#same').hidden=when==='wait'||!(when==='idle'?Object.keys(S.look.states[who]).length:mine);$('#suit').classList.toggle('on',suited(who))}
  markMode();markNow();thumbs();
  for(const k of['brightness','speed']){const r=$('#'+k);if(r){if(+r.value!==S.look[k])r.value=S.look[k];r.show()}}
}
function markNow(){for(const b of document.querySelectorAll('.when button'))b.classList.toggle('now',!!live&&live.app===who&&(live.doing||'idle')===b.dataset.when)}
let phase=0; // 壁纸走到第几秒
const FPS=20,cell=new Uint8ClampedArray(168); // 预览数据每秒 20 幅，和 settings.py 一致
async function load(id){
  if(frames[id])return;const s=(await api('wall/'+id)).join(''),d=new Uint8Array(s.length/2);
  for(let i=0;i<d.length;i++)d[i]=parseInt(s.substr(i*2,2),16);frames[id]={d,n:d.length/168};
}
function sample(id){ // 颜色流动时前后两幅混合，看着才顺；形状跳动时直接换，不留残影
  const f=frames[id];if(!f)return;
  const at=phase*FPS%f.n,a=at|0,k=at-a,p=a*168,q=(a+1)%f.n*168;
  for(let i=0;i<168;i+=3){
    const jump=Math.max(Math.abs(f.d[q+i]-f.d[p+i]),Math.abs(f.d[q+i+1]-f.d[p+i+1]),Math.abs(f.d[q+i+2]-f.d[p+i+2]))>40;
    for(let j=i;j<i+3;j++)cell[j]=jump?f.d[p+j]:f.d[p+j]+(f.d[q+j]-f.d[p+j])*k}
  return cell;
}
const picture=(app,s)=>sample(s==='idle'?wallOf(app):mineOf(app,s)||wallOf(app)); // 这个软件在这个状态时，灯板此刻的样子
function board(cv,c){
  const g=cv.getContext('2d'),p=cv.width/8;g.clearRect(0,0,cv.width,cv.height);if(!c)return;
  for(let k=0;k<56;k++){g.fillStyle=`rgb(${c[k*3]},${c[k*3+1]},${c[k*3+2]})`;g.fillRect(k%8*p+1,(k>>3)*p+1,p-2,p-2)}
}
function thumbs(){
  if(tab!=='walls')return;
  for(const w of S.walls)if(w.cv)board(w.cv,sample(w.id));
  for(const b of document.querySelectorAll('.when button'))board(b.firstChild,picture(who,b.dataset.when));
}

// ---- 动画 ----
function animate(ts){
  requestAnimationFrame(animate);
  const gone=ts-(animate.at??0),size=innerWidth+'x'+innerHeight;if(gone<30)return; // 每秒约 30 幅
  animate.at=ts;animate.n=(animate.n||0)+1;
  if(play)phase+=Math.min(.5,gone/1000)*S.look.speed;
  if(play||animate.still!==size){background(play?ts/1000:40);animate.still=play?'':size}
  if(play||animate.n%30===0)thumbs();if(!live)simulate();
}
function motion(){document.body.classList.toggle('still',!play);$('#play').checked=play;document.cookie='lp_motion='+(play?1:0)+';max-age=31536000;samesite=strict'}
function show(t){tab=t;for(const b of document.querySelectorAll('nav button'))b.classList.toggle('on',b.dataset.tab===t);$('#edit').hidden=t!=='edit';$('#walls').hidden=t!=='walls';if(t==='walls')thumbs()}

$('#play').onchange=()=>{play=$('#play').checked;motion()};
$('#undo').onclick=()=>{keys=JSON.parse(history.pop());group=null;refresh();touch();say('已撤销')};
$('#reset').onclick=()=>{group=null;change(()=>keys=structuredClone(S.defaults))};
for(const b of document.querySelectorAll('nav button'))b.onclick=()=>show(b.dataset.tab);
for(const b of document.querySelectorAll('#mode button'))b.onclick=()=>S&&setBoard(!!b.value);
$('#panel').onpointermove=e=>{const p=$('#panel'),r=p.getBoundingClientRect();p.style.setProperty('--mx',e.clientX-r.left+'px');p.style.setProperty('--my',e.clientY-r.top+'px')};
addEventListener('keydown',e=>{if(e.ctrlKey&&e.code==='KeyZ'&&!e.target.matches('input,textarea')&&history.length){e.preventDefault();$('#undo').click()}});
addEventListener('beforeunload',e=>{if(dirty)e.preventDefault()});
setInterval(()=>api('ping').catch(()=>{}),20000);
(async()=>{
  motion();background=Background($('#bg'));
  try{S=await api('state')}catch(e){return say(e.message,'bad')}
  for(const[,items]of S.groups)for(const a of items)acts[a.id]=a;
  keys=S.keys;savedText=JSON.stringify(keys);show('edit');refresh();drawWalls();
  if(S.note)say(S.note,'bad');
  try{const r=await fetch('/api/photo',{headers:{'X-Token':token}});device=Device($('#pad'),await createImageBitmap(await r.blob()));aura=Aura($('#aura'))}
  catch(e){say('设备图片显示不出来：'+e.message,'bad')}
  requestAnimationFrame(animate);listen();
  for(const id of[wallOf(who),...S.walls.filter(w=>w.cv).map(w=>w.id),...S.walls.map(w=>w.id)])await load(id); // 先读看得见的
})();

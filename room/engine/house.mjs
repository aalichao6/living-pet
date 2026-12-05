import {createInterface} from 'node:readline';
import {HOME_LAYOUT, HOME_ACTIONS, emptyHomeState, applyHomeAction, advanceHomeState, homeView, currentPosition, spotOf, beginRoute, endGardenWork} from './home-state.js';
import {createGarden, advanceGarden, applyGardenAction, gardenView} from '../public/garden-state.js';
import {createGardenCaretaker, planGardenAction, finish as finishGardenJob} from './garden-autonomy.js';
import {emptyRoomState, applyRoomAction, roomView, ROOM_ACTIONS} from './room-state.js';

const BOIL = 16000, STEEP = 4000, DRINK_MS = 10000;
let PET = (typeof process !== 'undefined' && process.env?.LIVING_PET_BOT_NAME?.trim()) || '小宠';
let OWNER = (typeof process !== 'undefined' && process.env?.LIVING_PET_OWNER_NAME?.trim()) || '主人';
const isPetCup = cup => Boolean(cup && cup.holder && cup.holder !== 'owner' && cup.holder !== OWNER && cup.holder !== '主人');
const clips = {dance:'跳舞',stretch:'伸懒腰',curtsy:'行礼',game:'玩游戏',fan:'扇风',mooncake:'吃月饼',eat_snack:'吃小鱼干',yawn:'打哈欠',nap:'打盹',idle_look:'东张西望',brush:'梳毛',idle_hum:'哼歌'};
const plans = {
  boil:['boil'],brew:['brew'],brew_cocoa:['brew_cocoa'],
  make_tea:['boil','brew','sip'],make_cocoa:['boil','brew_cocoa','sip'],
  window:['window'],sip:['sip'],serve_owner:['serve_owner'],
  tea_window:['boil','brew','window','sip'],cocoa_window:['boil','brew_cocoa','window','sip'],
  take_snack:['fetch_snack'],snack_eat:['fetch_snack'],eat_snack:['eat_snack'],
  change_outfit:['change_outfit']
};
const destinations = {boil:['kitchen','stove'],brew:['kitchen','stove'],brew_cocoa:['kitchen','stove'],fetch_snack:['kitchen','snack'],window:['balcony','chair'],change_outfit:['her_room','wardrobe']};
// 衣柜服装：原版蓝白女仆裙 + 新添的小黄花卫衣套（支持持久切换）
const OUTFITS = {
  default:{label:'蓝白女仆裙',short:'原版',desc:'蓝白荷叶边女仆裙与鲸鱼围裙'},
  claude_hoodie:{label:'小黄花卫衣套',short:'小黄花卫衣',desc:'米白拉链连帽卫衣、Claude挂牌、姜黄百褶蕾丝裙、小黄花堆堆袜、棕色玛丽珍鞋与橘黄小花发卡'}
};
const CHANGE_OUTFIT_MS = 2500;
const outfitKey = raw => {
  const k = String(raw||'').trim();
  const low = k.toLowerCase();
  const byAlias = {
    'default':'default','original':'default','maid':'default',
    '原版':'default','原来':'default','原来那套':'default','原本':'default','蓝白':'default','蓝白裙':'default','女仆裙':'default','蓝白女仆裙':'default',
    'claude_hoodie':'claude_hoodie','claude':'claude_hoodie','hoodie':'claude_hoodie','new':'claude_hoodie',
    '新衣服':'claude_hoodie','新套':'claude_hoodie','卫衣':'claude_hoodie','小黄花':'claude_hoodie','小黄花卫衣':'claude_hoodie','小黄花卫衣套':'claude_hoodie','米白卫衣':'claude_hoodie'
  };
  return Object.hasOwn(OUTFITS,k) ? k : (byAlias[k] || byAlias[low] || '');
};
const outfitOf = raw => {
  const k = outfitKey(raw);
  if(!k) throw Error('衣柜里没有这套衣服。可选 default（蓝白女仆裙）或 claude_hoodie（小黄花卫衣套）。');
  return [k, OUTFITS[k]];
};
// 热饮：杯子只有一只，里面是茶或热可可。递给她或冲好后默认直接捧着开喝。
const DRINK_BASE = {tea:'茶',cocoa:'可可'};
const DRINK_FULL = {tea:'热茶',cocoa:'热可可'};
const DRINK_THIRST = {tea:.34,cocoa:.38};
const COCOA_HUNGER = .04;
const drinkKey = cup => cup?.drink==='cocoa' ? 'cocoa' : 'tea';
const temperature = (at, now) => !at ? '空杯' : now-at < 90000 ? '热' : now-at < 300000 ? '温' : '凉';
const warmthDrink = (cup, now) => !cup ? '' : temperature(cup.at,now)+DRINK_BASE[drinkKey(cup)];
// 零食：另一只手，拿到手上默认直接开吃。厨房零食柜每样有库存，吃完要主人补货。
const SNACKS = {
  fish:{label:'小鱼干',unit:'一袋',hunger:.12,eatMs:6000},
  chips:{label:'薯片',unit:'一包',hunger:.14,eatMs:7500},
  chocolate:{label:'巧克力',unit:'一块',hunger:.10,eatMs:6000},
  rabbit:{label:'大白兔奶糖',unit:'一颗',hunger:.06,eatMs:5000}
};
const PANTRY_MAX = 6;
const fullPantry = () => Object.fromEntries(Object.keys(SNACKS).map(k=>[k,PANTRY_MAX]));
const snackKey = raw => {
  const k = String(raw||'').trim();
  const byLabel = {'小鱼干':'fish','薯片':'chips','巧克力':'chocolate','大白兔奶糖':'rabbit','大白兔':'rabbit','奶糖':'rabbit'};
  return Object.hasOwn(SNACKS,k) ? k : (byLabel[k] || '');
};
const snackOf = raw => {
  const k = snackKey(raw);
  if(!k) throw Error('零食柜里没有这一样。可选 fish（小鱼干）、chips（薯片）、chocolate（巧克力）、rabbit（大白兔奶糖）。');
  return [k, SNACKS[k]];
};
const lessHungry = (s,amount) => { if(s.home.needs) s.home.needs.hunger=Math.max(0,(Number(s.home.needs.hunger)||0)-amount); };
const lessThirsty = (s,amount) => { if(s.home.needs) s.home.needs.thirst=Math.max(0,(Number(s.home.needs.thirst)||0)-amount); };
function ensureItems(s, now=Date.now()) {
  if(!s.pantry || typeof s.pantry!=='object') s.pantry=fullPantry();
  else for(const k of Object.keys(SNACKS)){
    const v=Number(s.pantry[k]);
    s.pantry[k]=Number.isFinite(v)?Math.max(0,Math.min(PANTRY_MAX,Math.floor(v))):PANTRY_MAX;
  }
  if(s.cup && !s.cup.drink) s.cup.drink='tea';
  if(s.snack && !Object.hasOwn(SNACKS,s.snack.kind)) s.snack=null;
  if(s.snack && !s.snack.eatUntil) s.snack.eatUntil=(Number(s.snack.at)||now)+SNACKS[s.snack.kind].eatMs;
  if(s.snack===undefined) s.snack=null;
  if(!s.outfit || !Object.hasOwn(OUTFITS,s.outfit)) s.outfit='default';
}
const media = {watching:'B站播放器正在实播',opening:'正在打开B站播放器',browsing:'正在挑选B站内容',working:'正在工作区做东西',letter:'正在写信',letter_done:'刚写完一封信',work_done:'刚完成一项工作区任务'};
const log = (ctx, at, actor, text, kind='动作') => ctx.events.push({at,actor,text,kind});
function initial(now,legacy={}) {
  const h=emptyHomeState(now);
  const dest={desk:['her_room','desk'],bed:['her_room','bed'],sea:['balcony','chair'],sofa:['living','sofa']}[legacy.spot] || ['living','sofa'];
  const spot=spotOf(...dest);
  Object.assign(h,{room:dest[0],spot:dest[1],pose:spot.pose,elev:spot.elev||0,facing:spot.facing,kind:'idle',activity:'在'+spot.label,asleep:false,walking:false,route:null,dwell:null,command:null,freePos:null,sleepPending:false,lamp:legacy.lamp!==false});
  return {home:h,garden:createGarden(now),social:emptyRoomState(now),kettle:'empty',boilsAt:0,cup:null,snack:null,pantry:fullPantry(),outfit:'default',work:null,clip:null,hold:null,whaleLamp:legacy.lamp!==false,external:'idle',at:now};
}
function walk(s,room,spot,now) {
  const dest=Object.hasOwn(HOME_LAYOUT.spots,room) && Object.hasOwn(HOME_LAYOUT.spots[room],spot) && spotOf(room,spot);
  if (!dest) throw Error('这个家具位置不存在。先用 room_status 查看。');
  const h=s.home;
  if(h.asleep || h.sleepPending) throw Error(PET+'正在休息，先叫醒她。');
  if(h.needs.pain>=.7) throw Error('她现在身体不舒服，走不动。');
  h.dwell=null; h.command=null; h.freeTarget=null; h.reactionUntil=0;
  if(!h.route && h.room===room && h.spot===spot){
    Object.assign(h,{pose:dest.pose,elev:dest.elev||0,facing:dest.facing,activity:'在'+dest.label});
    return;
  }
  beginRoute(h,{room,spot,...dest,kind:'idle',actText:'在'+dest.label,walkText:'正往'+dest.label+'走',dwellMs:1},now,{});
}
function interrupt(s,ctx,now,why) {
  if(!s.work)return;
  if(s.work.phase==='drinking' || s.work.phase==='eating') s.home.kind=s.snack?'eat':(s.cup?.drinkUntil?'drink':'idle');
  log(ctx,now,PET,'中断了'+s.work.label+'，'+why,'中断');s.work=null;
}
function halt(s,now) {
  if(!s.home.route)return;
  const pos=currentPosition(s.home,now);
  s.home=applyHomeAction(s.home,{action:'place',pos,free:true,at:now}).state;
  s.home.activity='停下来';s.home.kind='idle';
}
function water(s,ctx,at,actor) {
  if(s.kettle==='boiling')return '水壶正在加热';
  s.kettle='boiling';s.boilsAt=at+BOIL;
  log(ctx,at,actor,'装水并打开水壶，开始烧水');return '装好水，开始烧水';
}
function nextStep(s,ctx,now) {
  const w=s.work;
  if(!w)return;
  if(!w.steps.length){s.work=null;return;}
  const step=w.steps[0];w.phase='arriving';w.due=now;
  const dest=destinations[step] || (step==='move' ? w.dest : null);
  if(dest){
    walk(s,...dest,now);
    w.due=s.home.route?.arriveAt || now;
    if(s.home.route)log(ctx,now,PET,'出发去'+spotOf(...dest).label,'出发');
  }
}
function heldSuffix(s,now) {
  const parts=[];
  if(isPetCup(s.cup)) parts.push('捧着'+warmthDrink(s.cup,now));
  if(s.snack) parts.push('拿着'+SNACKS[s.snack.kind].label+'吃');
  return parts.length ? '，手里'+parts.join('、') : '';
}
function finishDrink(s,ctx,at) {
  if(!isPetCup(s.cup))return;
  const key=drinkKey(s.cup), wd=warmthDrink(s.cup,at);
  lessThirsty(s,DRINK_THIRST[key]);
  if(key==='cocoa')lessHungry(s,COCOA_HUNGER);
  s.cup=null;
  if(!s.home.walking && !s.home.asleep){
    s.home.kind=s.snack?'eat':'idle';
    s.home.activity='捧着喝完了一杯'+wd+(s.snack?'，另一只手还拿着'+SNACKS[s.snack.kind].label+'吃':'');
  }
  log(ctx,at,PET,'捧着喝完了一小杯'+wd);
}
function finishSnack(s,ctx,at) {
  if(!s.snack)return;
  const item=SNACKS[s.snack.kind];
  lessHungry(s,item.hunger);
  s.snack=null;
  if(s.work?.phase!=='drinking' && !s.cup?.drinkUntil && !s.home.walking && !s.home.asleep){
    s.home.kind='idle';
    s.home.activity='把手里的'+item.label+'吃完了'+(isPetCup(s.cup)?'，另一只手还捧着'+warmthDrink(s.cup,at):'');
  }
  log(ctx,at,PET,'把手里的'+item.label+'吃完了');
}
function settle(s,ctx,now) {
  const w=s.work;
  if(!w || now<w.due)return;
  const step=w.steps[0];
  if(w.phase==='arriving'){
    const dest=destinations[step] || (step==='move' ? w.dest : null);
    if(dest && (s.home.walking || s.home.room!==dest[0] || s.home.spot!==dest[1])){
      interrupt(s,ctx,now,'路线已改变');return;
    }
    if(step==='boil'){
      if(s.kettle!=='boiled')water(s,ctx,now,PET);
      if(s.kettle==='boiling'){w.phase='waiting';w.due=s.boilsAt;s.home.activity='在灶台等水烧开';return;}
    } else if(step==='brew' || step==='brew_cocoa'){
      const drink=step==='brew_cocoa'?'cocoa':'tea';
      if(s.kettle!=='boiled' || s.cup){interrupt(s,ctx,now,s.cup?'杯里还有'+warmthDrink(s.cup,now):'还没有烧开的水');return;}
      w.phase='steeping';w.drink=drink;w.due=now+STEEP;
      s.home.activity=drink==='cocoa'?'正在冲泡热可可':'正在冲泡热茶';
      log(ctx,now,PET,drink==='cocoa'?'用烧开的水冲泡热可可':'用烧开的水泡茶');return;
    } else if(step==='fetch_snack'){
      const [kind,item]=snackOf(w.snack);
      if(s.snack){interrupt(s,ctx,now,'正在吃手里的'+SNACKS[s.snack.kind].label);return;}
      if((s.pantry[kind]||0)<=0){interrupt(s,ctx,now,'零食柜里的'+item.label+'吃完了');return;}
      s.pantry[kind]-=1;
      const eatUntil=now+item.eatMs;
      s.snack={kind,at:now,eatUntil,by:PET};
      w.phase='eating';w.due=eatUntil;
      s.home.kind='eat';
      s.home.activity='从零食柜拿了'+item.label+'拿在手上吃';
      log(ctx,now,PET,'从厨房零食柜拿了'+item.unit+item.label+'拿在手上开吃（剩余'+s.pantry[kind]+'份）');return;
    } else if(step==='window'){
      s.home.activity='坐在蓝毯躺椅上，面朝观景窗看鱼'+heldSuffix(s,now);
      log(ctx,now,PET,s.home.activity);
    } else if(step==='move'){
      log(ctx,now,PET,'到了'+spotOf(...w.dest).label);
    } else if(step==='sip'){
      if(!isPetCup(s.cup)){interrupt(s,ctx,now,'手里没有热饮');return;}
      const wd=warmthDrink(s.cup,now);
      const drinkUntil=s.cup.drinkUntil && s.cup.drinkUntil>now ? s.cup.drinkUntil : now+DRINK_MS;
      s.cup.drinkUntil=drinkUntil;
      w.phase='drinking';w.due=drinkUntil;
      s.home.kind='drink';s.home.activity='双手捧着'+wd+'小口喝';
      log(ctx,now,PET,'双手捧着'+wd+'开始喝');return;
    } else if(step==='serve_owner'){
      if(!isPetCup(s.cup)){interrupt(s,ctx,now,'手里没有热饮');return;}
      const wd=warmthDrink(s.cup,now);
      delete s.cup.drinkUntil;
      s.cup.holder='主人';s.home.activity='把'+wd+'递给了主人';
      log(ctx,now,PET,'把自己捧着的'+wd+'递给了主人');
    } else if(step==='eat_snack'){
      if(!s.snack){interrupt(s,ctx,now,'手里没有零食');return;}
      w.phase='eating';w.due=s.snack.eatUntil||now+4000;
      s.home.kind='eat';return;
    } else if(step==='change_outfit'){
      const [kind,item]=outfitOf(w.outfit);
      if(s.outfit===kind){
        s.home.activity='在衣柜前看了看，身上已经穿着'+item.label;
      }else{
        w.phase='changing';w.due=now+CHANGE_OUTFIT_MS;
        s.home.kind='idle';s.home.activity='在衣柜前换'+item.label;
        log(ctx,now,PET,'打开卧室衣柜，开始换上'+item.label);return;
      }
    }
  } else if(w.phase==='steeping'){
    const drink=w.drink==='cocoa'?'cocoa':'tea', full=DRINK_FULL[drink];
    if(s.cup || s.kettle!=='boiled'){interrupt(s,ctx,now,'茶具刚被用过');return;}
    s.kettle='empty';
    const hasLaterSteps=w.steps.length>1;
    s.cup=hasLaterSteps?{holder:PET,drink,at:now}:{holder:PET,drink,at:now,drinkUntil:now+DRINK_MS};
    s.home.kind=hasLaterSteps?s.home.kind:'drink';
    s.home.activity=hasLaterSteps?('端着刚泡好的'+full):('双手捧着刚泡好的'+full+'小口喝');
    log(ctx,now,PET,drink==='cocoa'?'冲好热可可倒进杯里，双手捧在手上':'泡好热茶并倒进杯里，双手捧在手上');
  } else if(w.phase==='drinking'){
    if(isPetCup(s.cup)) finishDrink(s,ctx,now);
  } else if(w.phase==='eating'){
    if(s.snack) finishSnack(s,ctx,now);
  } else if(w.phase==='changing'){
    const [kind,item]=outfitOf(w.outfit);
    s.outfit=kind;
    s.home.kind='react_happy';
    s.home.activity='在衣柜前换好了'+item.label;
    log(ctx,now,PET,'在衣柜前换上了'+item.label);
  }
  w.steps.shift();nextStep(s,ctx,now);
}
function caretaker(s,now,allow=false){
  return createGardenCaretaker({homeFile:'home',gardenFile:'garden',
    getEnv:()=>({directed:true,allowGardenPlan:allow && !s.work && !s.hold}),
    storage:{loadHomeState:()=>s.home,saveHomeState:(_,h)=>(s.home=h),loadGarden:()=>s.garden,saveGarden:(_,g)=>(s.garden=g)}});
}
function tick(s,ctx,now) {
  let cursor=s.at;
  for(let i=0;i<48;i++){
    const times=[s.boilsAt,s.work?.due,s.cup?.drinkUntil,s.snack?.eatUntil,s.home.route?.arriveAt,s.home.dwell?.until,s.hold?.until,s.clip?.until].filter(t=>t>cursor && t<=now);
    const at=times.length?Math.min(...times):now;
    const wasWalking=s.home.walking;
    const wasAsleep=s.home.asleep;
    const oldReceipts=new Set((s.garden.care?.recent||[]).map(e=>e.id));
    if(s.garden.care?.task || s.garden.care?.queue?.length || s.garden.care?.pendingConflict || s.garden.care?.forceUntil>at){
      const result=caretaker(s,at,s.garden.care.forceUntil>at).tick(at);
      s.home=result.state;
      for(const e of s.garden.care.recent||[])if(!oldReceipts.has(e.id))log(ctx,e.at,PET,e.message,'菜园');
    }else s.home=advanceHomeState(s.home,at,{directed:true}).state;
    if(wasWalking&&!s.home.walking&&!s.work)log(ctx,at,PET,'到达'+(spotOf(s.home.room,s.home.spot)?.label||'指定的位置'),'到达');
    if(wasAsleep!==s.home.asleep)log(ctx,at,PET,s.home.asleep?'已在床上睡着':'已经醒来');
    if(s.boilsAt && at>=s.boilsAt){s.kettle='boiled';log(ctx,s.boilsAt,'水壶','水烧开了，水壶自动断电');s.boilsAt=0;}
    if(s.hold && at>=s.hold.until){s.hold=null;log(ctx,at,'房间','抱起操作结束，'+PET+'留在原处');}
    if(s.clip && at>=s.clip.until){log(ctx,s.clip.until,PET,'结束了'+s.clip.label);s.clip=null;}
    if(s.cup?.drinkUntil && at>=s.cup.drinkUntil && s.work?.phase!=='drinking') finishDrink(s,ctx,s.cup.drinkUntil);
    if(s.snack?.eatUntil && at>=s.snack.eatUntil && s.work?.phase!=='eating') finishSnack(s,ctx,s.snack.eatUntil);
    for(let j=0;s.work && s.work.due<=at && j<9;j++)settle(s,ctx,at);
    cursor=at;if(at>=now)break;
  }
  s.garden=advanceGarden(s.garden,now);s.at=now;
}
function act(s,ctx,op,arg,actor,now) {
  const a=arg.action;
  if(op==='cancel_job'){
    if(!ctx.scope || ctx.source!=='自主时间')throw Error('没有对应的自主时间行动');
    if(s.work?.scope===ctx.scope){interrupt(s,ctx,now,'主人开始聊天');halt(s,now);}
    if(s.clip?.scope===ctx.scope){log(ctx,now,PET,'停下了'+s.clip.label,'中断');s.clip=null;}
    const care=s.garden.care, job=care.task;
    if(job?.requestId===ctx.scope){s.home=endGardenWork(s.home,job,now,'主人开始聊天');finishGardenJob(s.garden,job,false,'自主菜园行动已暂停',now,'cancelled');log(ctx,now,PET,'暂停了手头的菜园行动','中断');}
    if(care.queue.some(j=>j.requestId===ctx.scope)){
      care.queue=care.queue.filter(j=>j.requestId!==ctx.scope);
      const receipt=care.receipts.find(r=>r.requestId===ctx.scope);if(receipt)Object.assign(receipt,{status:'cancelled',message:'自主时间已暂停',at:now});
    }
    return {message:'已核对并暂停这个自主时间动作'};
  }
  if(op==='garden' || op==='garden_control'){
    if(op==='garden_control' && s.work && !['auto'].includes(arg.type))throw Error('她在做另一件事，等她做完或先叫停。');
    const r=op==='garden'?applyGardenAction(s.garden,arg,now):caretaker(s,now,true).control(arg,now);
    if(!r.ok)throw Error(r.message);
    if(op==='garden')s.garden=r.state;
    log(ctx,now,actor,r.message,'菜园');return {message:r.message,conflict:r.conflict,pending:r.pending};
  }
  if(a==='garden_care'){
    if(!s.garden.care.autoEnabled)throw Error('自主照料已暂停');
    const job=planGardenAction(s.garden,s.garden.care.rotation,now);
    if(!job)throw Error('菜园现在没有待办');
    return act(s,ctx,'garden_control',ctx.scope?{...job,requestId:ctx.scope}:job,actor,now);
  }
  if(a==='note_event'){
    const notices={tv_start:'开启了本次电视投屏',tv_stop:'结束了本次电视投屏',invite:'邀请'+PET+'一起在窗边坐坐',tv_join:'邀请'+PET+'一起看电视'};
    if(!Object.hasOwn(notices,arg.note))throw Error('没有这项房间事件');
    log(ctx,now,actor,notices[arg.note]);return {message:notices[arg.note]};
  }
  if(a==='whale_lamp'){s.whaleLamp=typeof arg.on==='boolean'?arg.on:!s.whaleLamp;const message=(s.whaleLamp?'打开':'关上')+'了暖色鲸鱼灯';log(ctx,now,actor,message);return {message};}
  if(a==='owner_boil'){if(s.kettle==='boiled')throw Error('水已经烧开，可以直接泡茶或冲热可可');return {message:water(s,ctx,now,actor)};}
  if(a==='owner_brew' || a==='owner_brew_cocoa'){
    const drink=(a==='owner_brew_cocoa' || arg.drink==='cocoa')?'cocoa':'tea', full=DRINK_FULL[drink];
    if(s.kettle!=='boiled'||s.cup||s.work?.phase==='steeping')throw Error('需要烧开的水和空杯');
    s.cup={holder:'主人',drink,at:now};s.kettle='empty';
    log(ctx,now,actor,drink==='cocoa'?'用烧开的水冲了一杯热可可':'用烧开的水泡了一杯热茶');
    return {message:'主人端着一杯新泡的'+full};
  }
  if(a==='offer'){
    if(s.home.asleep||s.home.sleepPending)throw Error(PET+'正在休息，先叫醒她再递热饮');
    if(s.cup?.holder!=='主人')throw Error('主人手里还没有泡好的热饮');
    const wd=warmthDrink(s.cup,now);
    s.cup.holder=PET;
    s.cup.drinkUntil=now+DRINK_MS;
    if(!s.home.walking){
      s.home.kind='drink';
      s.home.activity='双手捧着主人递来的'+wd+'小口喝';
    }
    log(ctx,now,'主人','把'+wd+'递给了'+PET+'，她双手接过来捧着开喝');
    return {message:PET+'双手捧着'+wd+'小口开喝'};
  }
  if(a==='give_snack'){
    if(s.home.asleep||s.home.sleepPending)throw Error(PET+'正在休息，先叫醒她再递零食');
    const [kind,item]=snackOf(arg.snack||arg.target);
    if(s.snack)throw Error('她正在吃手里的'+SNACKS[s.snack.kind].label+'，等吃完再递别的');
    if((s.pantry[kind]||0)<=0)throw Error('零食柜里的'+item.label+'吃完了，请先补货');
    s.pantry[kind]-=1;
    s.snack={kind,at:now,eatUntil:now+item.eatMs,by:'主人'};
    if(!s.home.walking && s.work?.phase!=='drinking' && !s.cup?.drinkUntil){
      s.home.kind='eat';
      s.home.activity='接过主人递来的'+item.label+'拿在手上吃';
    }
    log(ctx,now,'主人','从零食柜拿了'+item.unit+item.label+'递给'+PET+'，她接过来拿在手上开吃（剩余'+s.pantry[kind]+'份）');
    return {message:PET+'接过'+item.label+'，拿在手上开吃（柜里剩 '+s.pantry[kind]+' 份）'};
  }
  if(a==='restock_snacks'){
    const targetRaw=String(arg.snack||arg.target||'').trim();
    const keys=targetRaw && targetRaw!=='all' ? [snackOf(targetRaw)[0]] : Object.keys(SNACKS);
    const added=[];
    for(const k of keys){
      const diff=PANTRY_MAX-(s.pantry[k]||0);
      if(diff>0){s.pantry[k]=PANTRY_MAX;added.push(SNACKS[k].label+'+'+diff);}
    }
    if(!added.length)return {message:'零食柜已经是满的，不用补货'};
    const detail=added.join('、');
    log(ctx,now,actor,'补满了厨房零食柜（'+detail+'）');
    return {message:'零食柜已补满：'+detail};
  }
  if(a==='switch_outfit'){
    if(s.home.asleep||s.home.sleepPending)throw Error(PET+'正在休息，等醒来再换衣服吧');
    const [kind,item]=outfitOf(arg.outfit||arg.target);
    if(s.outfit===kind)return {message:'她现在正穿着'+item.label};
    s.outfit=kind;
    if(!s.home.walking){
      s.home.kind='react_happy';
      s.home.activity='换上了'+item.label;
    }
    log(ctx,now,actor,(actor==='主人'?'帮'+PET+'换上了':'换上了')+item.label);
    return {message:'已换上'+item.label};
  }
  if(a==='stop'){interrupt(s,ctx,now,'行动已停止');halt(s,now);s.clip=null;log(ctx,now,actor,'停止当前房间行动');return {message:'已停下，水壶按自身开关工作'};}
  if(a==='pickup'){if(s.home.asleep || s.hold)throw Error('现在抱不起来');interrupt(s,ctx,now,'被主人抱起来');halt(s,now);s.hold={until:now+45000};log(ctx,now,actor,'把'+PET+'抱起来');return {message:'已抱起'};}
  if(s.hold && a!=='place')throw Error('她正在主人怀里，先放下她');
  if(a==='clip'){if(!Object.hasOwn(clips,arg.clip)||s.home.asleep)throw Error('现在不能播放这个动作');interrupt(s,ctx,now,'换了动作');halt(s,now);s.clip={clip:arg.clip,label:clips[arg.clip],at:now,until:now+5200,scope:ctx.scope};log(ctx,now,PET,'开始'+s.clip.label+'（'+actor+'发起）');return {message:'开始'+s.clip.label};}
  if(a==='command'||Object.hasOwn(plans,a)){
    if(s.home.asleep||s.home.sleepPending)throw Error(PET+'在休息，请先叫醒她');
    if(s.garden.care.task)throw Error(PET+'正在照料菜园');
    if((a==='brew'||a==='brew_cocoa')&&(s.kettle!=='boiled'||s.cup))throw Error('要先烧开水并腾出空杯');
    if((a==='make_tea'||a==='make_cocoa')&&s.cup)throw Error(isPetCup(s.cup)?PET+'手里已经捧着'+warmthDrink(s.cup,now)+'了':'杯子在主人手里，先腾出空杯');
    if(['sip','serve_owner'].includes(a)&&!isPetCup(s.cup))throw Error(PET+'手里没有热饮');
    if(a==='eat_snack'&&!s.snack)throw Error(PET+'手里没有正在吃的零食');
    let chosenSnack='', chosenSnackLabel='';
    if(a==='take_snack'||a==='snack_eat'){
      const [k,item]=snackOf(arg.snack||arg.target);
      if(s.snack)throw Error('她正在吃手里的'+SNACKS[s.snack.kind].label+'，等吃完再去拿别的');
      if((s.pantry[k]||0)<=0)throw Error('零食柜里的'+item.label+'吃完了，请先补货');
      chosenSnack=k;chosenSnackLabel=item.label;
    }
    let chosenOutfit='', chosenOutfitLabel='';
    if(a==='change_outfit'){
      const [k,item]=outfitOf(arg.outfit||arg.target);
      if(s.outfit===k)return {message:'她身上现在正穿着'+item.label};
      chosenOutfit=k;chosenOutfitLabel=item.label;
    }
    const dest=[arg.room,arg.spot];
    if(a==='command'&&!Object.hasOwn(HOME_LAYOUT.spots[dest[0]]||{},dest[1]))throw Error('未知的家具位置');
    if(s.work?.label===a && (a!=='command'||s.work.dest.join('/')===dest.join('/')) && (!chosenSnack||s.work.snack===chosenSnack) && (!chosenOutfit||s.work.outfit===chosenOutfit))return {message:'这一项已在进行'};
    if((a==='tea_window'||a==='cocoa_window') && s.cup?.holder==='主人')throw Error('杯子在主人手里，等递杯后再去');
    if(a==='tea_window' && isPetCup(s.cup) && drinkKey(s.cup)!=='tea')throw Error('杯里装的是热可可，先喝完再泡茶');
    if(a==='cocoa_window' && isPetCup(s.cup) && drinkKey(s.cup)!=='cocoa')throw Error('杯里装的是茶，先喝完再冲热可可');
    interrupt(s,ctx,now,'改做另一件事');
    const steps=a==='command'?['move']:[...plans[a]];
    if((a==='tea_window'||a==='cocoa_window') && isPetCup(s.cup)){delete s.cup.drinkUntil; steps.splice(0,steps.length,'window','sip');}
    if((a==='make_tea'||a==='make_cocoa'||a==='tea_window'||a==='cocoa_window') && s.kettle==='boiled' && steps[0]==='boil') steps.shift();
    s.work={label:a,steps,dest,snack:chosenSnack,outfit:chosenOutfit,source:ctx.source,scope:ctx.scope};
    const planLabel={
      command:'前往'+(spotOf(...dest)?.label||''),
      window:'去窗边坐着看鱼',
      tea_window:'泡茶后端到窗边喝',
      cocoa_window:'冲热可可后端到窗边喝',
      make_tea:'去厨房泡一杯热茶捧着喝',
      make_cocoa:'去厨房冲一杯热可可捧着喝',
      boil:'烧水',
      brew:'泡茶喝',
      brew_cocoa:'冲热可可喝',
      sip:'捧着喝杯中的'+(warmthDrink(s.cup,now)||'热饮'),
      serve_owner:'把杯中的'+(warmthDrink(s.cup,now)||'热饮')+'递给主人',
      take_snack:'去零食柜拿'+chosenSnackLabel+'吃',
      eat_snack:'把手里剩下的'+(s.snack?SNACKS[s.snack.kind].label:'零食')+'吃完',
      snack_eat:'去零食柜拿'+chosenSnackLabel+'吃',
      change_outfit:'去卧室衣柜换上'+chosenOutfitLabel
    }[a];
    log(ctx,now,actor,'发起'+planLabel,'安排');
    nextStep(s,ctx,now);tick(s,ctx,now);return {message:s.work?'已经开始，'+s.home.activity:'动作已完成'};
  }
  if(!HOME_ACTIONS.includes(a))throw Error('没有这项家具操作');
  if(['place','go','sleep','wake'].includes(a))interrupt(s,ctx,now,'换了行动');
  if(a==='place')s.hold=null;
  const safe={at:now,action:a,text:arg.text,pos:arg.pos,free:arg.free===true,on:arg.on};
  const r=applyHomeAction(s.home,safe);
  if(!r.changed)throw Error(a==='wake'?'她已经醒着':'动作没有生效');
  s.home=r.state;
  if(ROOM_ACTIONS.includes(a))s.social=applyRoomAction(s.social,safe).state;
  const message=(r.event?.text||a).replaceAll('有人','主人').replace('你把她','主人把'+PET);
  log(ctx,now,actor,message+(r.event?.reaction?'，'+r.event.reaction:''));
  return {message,event:r.event};
}
export function handle(q) {
  if (typeof q?.botName === 'string' && q.botName.trim()) PET = q.botName.trim();
  if (typeof q?.ownerName === 'string' && q.ownerName.trim()) OWNER = q.ownerName.trim();
  const now=q.now??Date.now(),s=q.state||initial(now,q.legacy),ctx={events:[],source:q.source,scope:q.scope};
  ensureItems(s,now);
  tick(s,ctx,now);
  if(q.external && q.external!==s.external){
    if(media[q.external]){
      log(ctx,now,PET,media[q.external],'联动');
      const h=s.home;
      if(!q.external.endsWith('_done') && !s.work && !s.hold && !h.route && !h.asleep && !h.sleepPending && h.needs.pain<.7 && !s.garden.care.task){
        const dest=['letter','working'].includes(q.external)?['her_room','desk']:['living','tv'];
        if(h.room!==dest[0]||h.spot!==dest[1])walk(s,...dest,now);
      }
    }
    else if(media[s.external]&&!s.external.endsWith('_done'))log(ctx,now,PET,media[s.external]+'的状态已结束','联动');
    s.external=q.external;
  }
  let result={};
  if(q.op && q.op!=='state'){
    const before=structuredClone(s),n=ctx.events.length;
    try{result=act(s,ctx,q.op,q.args,q.actor,now);tick(s,ctx,now);}
    catch(e){Object.assign(s,before);ctx.events.length=n;result={error:e.message};}
  }
  const v=homeView(s.home,now);v.room=roomView(s.social,now);
  const garden=gardenView(s.garden,now);garden.care.character=v.her;
  const dk=s.cup?drinkKey(s.cup):'';
  v.life={
    kettle:s.kettle,
    remaining:Math.max(0,Math.ceil((s.boilsAt-now)/1000)),
    botName:PET,
    ownerName:OWNER,
    cup:s.cup?(isPetCup(s.cup)?PET:OWNER):'',
    cupOwner:s.cup?(isPetCup(s.cup)?'pet':'owner'):'',
    drink:dk,
    drinkLabel:s.cup?warmthDrink(s.cup,now):'',
    drinking:Boolean(isPetCup(s.cup) && (s.work?.phase==='drinking' || s.cup?.drinkUntil)),
    temperature:temperature(s.cup?.at,now),
    snack:s.snack?.kind||'',
    snackLabel:s.snack?SNACKS[s.snack.kind].label:'',
    eating:Boolean(s.snack),
    pantry:{...s.pantry},
    pantryMax:PANTRY_MAX,
    outfit:s.outfit,
    outfitLabel:OUTFITS[s.outfit]?.label||'蓝白女仆裙',
    outfits:Object.entries(OUTFITS).map(([id,o])=>({id,label:o.label,short:o.short,desc:o.desc})),
    whaleLamp:s.whaleLamp,
    work:s.work?.label||'',
    external:media[s.external]||'',
    clip:s.clip,
    held:!!s.hold
  };
  return {state:s,home:v,garden,events:ctx.events,result};
}
if(process.argv[1]?.endsWith('house.mjs')){
  for await(const line of createInterface({input:process.stdin,crlfDelay:Infinity})){
    try{console.log(JSON.stringify(handle(JSON.parse(line))));}
    catch(e){console.log(JSON.stringify({fault:e.message}));}
  }
}

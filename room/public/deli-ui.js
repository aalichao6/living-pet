import {mealDefaults} from './bakery-goods.js';
import {mealIds} from './deli-menu.js';

export function deliPanel({act,focus,inside,seat}){
  const el=id=>document.getElementById(id);
  const zone=el('deliZone'),grid=el('deliChoices'),buy=el('deliBuy'),treat=el('deliTreat'),take=el('deliEat');
  let picked='dumplings',last='',life;
  function open(){
    zone.open=true;requestAnimationFrame(()=>zone.scrollIntoView({block:'nearest'}));
  }
  function sync(data){
    life=data;
    const menu=data?.deli,items=menu?.items||mealDefaults,coins=Number(menu?.coins??data?.shop?.coins??0);
    el('deliCoins').textContent=coins;
    const sig=JSON.stringify(items.map(it=>[it.id,it.price,it.short,it.owned,it.desc]));
    if(sig!==last){
      last=sig;
      grid.replaceChildren(...items.map(it=>{
        const b=document.createElement('button');b.type='button';b.dataset.meal=it.id;
        b.title=it.desc||it.label;
        const i=document.createElement('i'),j=mealIds.indexOf(it.id);i.setAttribute('aria-hidden','true');
        i.style.backgroundPosition=(j%4)*100/3+'% '+Math.floor(j/4)*100+'%';
        const name=document.createElement('span'),p=document.createElement('em');
        name.textContent=it.short||it.label;
        p.textContent=it.price+' 金币'+(it.owned?' · 盒×'+it.owned:'');
        name.append(p);b.append(i,name);
        b.onclick=()=>{picked=it.id;sync(life);open()};
        return b;
      }));
    }
    const sel=items.find(it=>it.id===picked)||items[0];
    if(!sel){buy.disabled=treat.disabled=take.disabled=true;el('deliNote').textContent='今日菜单暂不可用';return}
    picked=sel.id;
    for(const b of grid.children)b.setAttribute('aria-pressed',String(b.dataset.meal===picked));
    el('deliNote').textContent=sel.label+' · '+(sel.desc||'今日现做');
    const diff=sel.price-coins;
    const current=items.find(it=>it.id===menu?.order);
    const busy=Boolean(current||data?.snack);
    buy.disabled=!menu||busy||diff>0;treat.disabled=!menu||busy;
    buy.textContent=diff>0?'她还差 '+diff+' 金':'她去买 · '+sel.price+' 金';
    take.hidden=!sel.owned;take.disabled=busy;take.textContent='吃餐盒里的'+sel.label+'（'+(sel.owned||0)+'）';
    const resume=el('deliResume');
    resume.hidden=!(data?.snack && !data.eating && mealIds.includes(data.snack));
    resume.textContent='接着吃'+(data?.snackLabel||'');
    el('deliStatus').textContent=current?(menu.progress||'已安排去吃')+current.label:
      !resume.hidden?'已经取餐，可继续吃，不用再买。':
      data?.snack?'手上还有'+(data.snackLabel||'吃的')+'，吃完再点。':'上菜时扣菜园金币。你请客，她的金币不变。';
  }
  el('deliChip').onclick=()=>{focus();open()};
  el('infoOpenDeli').onclick=()=>{el('info').classList.add('hide');open()};
  el('deliSeat').onclick=seat;el('deliResume').onclick=()=>act('eat_snack');
  el('deliOutside').onclick=focus;el('deliInside').onclick=inside;
  buy.onclick=()=>act('buy_meal',{meal:picked});
  treat.onclick=()=>act('owner_buy_meal',{meal:picked});
  take.onclick=()=>act('eat_meal',{meal:picked});
  sync();
  return sync;
}

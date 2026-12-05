const _pet = () => globalThis.__PET_NAME__ || '小宠';
const byId=id=>document.getElementById(id);
let viewId='',unlocked=false,request=null,conversationKey='';
export const endpoint=path=>'/room'+path;
async function api(path,body){
  const res=await fetch(endpoint('/api/'+path),{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined,cache:'no-store'});
  const type=res.headers.get('content-type')||'';
  const data=type.includes('json')?await res.json():{error:await res.text()};
  if(!res.ok||data.ok===false)throw Error(data.error||data.message||'房间连接失败');
  return data;
}
export function reflectAccess(value){
  unlocked=value===true;
  byId('pairForm').hidden=unlocked;
  byId('chatForm').hidden=!unlocked;
  byId('lockRoom').hidden=!unlocked;
  byId('qqChip').title=unlocked?`房间已解锁，打开和${_pet()}的私聊`:'用本机口令解锁房间';
  if(!unlocked){byId('chatLog').replaceChildren();viewId='';conversationKey='';}
}
export function needsUnlock(openChat){
  if(unlocked)return false;
  openChat(true);byId('pairCode').focus();return true;
}
function say(role,text){
  const el=document.createElement('div');el.className='chat-msg '+role;el.textContent=text;
  const log=byId('chatLog');log.append(el);log.scrollTop=log.scrollHeight;return el;
}
export async function syncChat(force=false){
  if(!unlocked || request)return;
  const data=await api('recent');const key=data.view+':'+(data.turns.at(-1)?.id||'');
  if(force||key!==conversationKey){
    byId('chatLog').replaceChildren();
    for(const t of data.turns){say('me',t.user);say('her',t.assistant);}
    conversationKey=key;
  }
  viewId=data.view;
}
export function wireChat(openChat,refresh,toast,bubble){
  byId('qqChip').onclick=()=>openChat(true);
  byId('pairForm').onsubmit=async e=>{
    e.preventDefault();
    try{await api('pair',{code:byId('pairCode').value.trim()});byId('pairCode').value='';reflectAccess(true);await refresh();await syncChat(true);toast('房间已解锁');}
    catch(error){toast(error.message);}
  };
  byId('lockRoom').onclick=async()=>{try{await api('logout',{});reflectAccess(false);await refresh();}catch(e){toast(e.message);}};
  let uncertain=null;
  byId('chatForm').onsubmit=async e=>{
    e.preventDefault();if(request||needsUnlock(openChat))return;
    const input=byId('chatInput'),text=input.value.trim();if(!text)return;
    try{
      await syncChat();
      const id=uncertain?.text===text&&uncertain.view===viewId?uncertain.id:crypto.randomUUID();
      request={id,text,view:viewId};uncertain=request;byId('chatSend').disabled=true;
      const line=say('me',text);const waiting=say('her',`${_pet()}正在想…`);
      try{
        const out=await api('chat',request);waiting.textContent=out.assistant;
        bubble(out.assistant.slice(0,100),5000);input.value='';uncertain=null;
      }catch(error){line.remove();waiting.remove();throw error;}
    }catch(error){toast(error.message);}
    finally{request=null;byId('chatSend').disabled=false;syncChat(true).catch(()=>{});}
  };
}
export function invite(openChat,message){
  openChat(true);if(!unlocked)return;
  byId('chatInput').value=message;byId('chatForm').requestSubmit();
}

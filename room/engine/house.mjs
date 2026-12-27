import {eyeFrame,turnEyes,poseKey,bindGaze,wrap} from '../public/sight.js';
import {deliName,isMeal,mealIds,specials} from '../public/deli-menu.js';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createInterface} from 'node:readline';
import {navigation,turnTarget,walkingPoint} from './explore.js';
import {freeGround} from '../public/walkways.js';
import {normalizeFreePoint,roomAtPoint,currentFacing,HOME_LAYOUT, HOME_ACTIONS, emptyHomeState, applyHomeAction, advanceHomeState, homeView, currentPosition, spotOf, beginRoute, endGardenWork, directedTrip, completeTrip, FURNITURE_USES} from './home-state.js';
import {createGarden, advanceGarden, applyGardenAction, gardenView} from '../public/garden-state.js';
import {createGardenCaretaker, planGardenAction, restReason, queueEntry, matchingJob, finish as finishGardenJob} from './garden-autonomy.js';
import {emptyRoomState, applyRoomAction, roomView, ROOM_ACTIONS} from './room-state.js';

let PET = (typeof process !== 'undefined' && process.env?.LIVING_PET_BOT_NAME?.trim()) || '小宠';
let OWNER = (typeof process !== 'undefined' && process.env?.LIVING_PET_OWNER_NAME?.trim()) || '主人';
const isPetCup = cup => Boolean(cup && cup.holder && cup.holder !== 'owner' && cup.holder !== OWNER && cup.holder !== '主人');
const isOwnerActor = a => a === '主人' || a === OWNER || a === 'owner';
const isPetActor = a => Boolean(a && !isOwnerActor(a));

const BOIL = 16000, STEEP = 4000, DRINK_MS = 10000;
const clips = {dance:'跳舞',stretch:'伸懒腰',curtsy:'行礼',game:'玩游戏',fan:'扇风',mooncake:'吃月饼',eat_snack:'吃小鱼干',yawn:'打哈欠',nap:'打盹',idle_look:'东张西望',brush:'梳毛',idle_hum:'哼歌'};
const plans = {
  boil:['boil'],brew:['brew'],brew_cocoa:['brew_cocoa'],
  make_tea:['boil','brew','sip'],make_cocoa:['boil','brew_cocoa','sip'],
  window:['window'],sip:['sip'],serve_owner:['serve_owner'],
  tea_window:['boil','brew','window','sip'],cocoa_window:['boil','brew_cocoa','window','sip'],
  take_snack:['fetch_snack'],snack_eat:['fetch_snack'],eat_snack:['eat_snack'],
  buy_meal:['order_meal','serve_meal'],owner_buy_meal:['order_meal','serve_meal'],
  buy_dessert:['buy_dessert'],shop_buy:['buy_dessert'],
  change_outfit:['change_outfit'],
  tree_light:['tree_light'],
  snow_globe:['snow_globe']
};
const destinations = {order_meal:['deli','counter'],serve_meal:['deli','window'],boil:['kitchen','stove'],brew:['kitchen','stove'],brew_cocoa:['kitchen','stove'],fetch_snack:['kitchen','snack'],buy_dessert:['bakery','counter'],window:['balcony','chair'],change_outfit:['her_room','wardrobe'],tree_light:['living','shelf'],snow_globe:['her_room','desk']};
// 衣柜服装：原版蓝白女仆裙 + 小黄花卫衣套 + 雪落鲸背（冬夜暖光） + 春和景明-百褶藏鲸 + 糖霜小鲸 + 雪绒鲸（支持持久切换）
const OUTFITS = {
  default:{label:'蓝白女仆裙',short:'原版',desc:'蓝白荷叶边女仆裙与鲸鱼围裙'},
  claude_hoodie:{label:'小黄花卫衣套',short:'小黄花卫衣',desc:'米白拉链连帽卫衣、Claude挂牌、姜黄百褶蕾丝裙、小黄花堆堆袜、棕色玛丽珍鞋与橘黄小花发卡'},
  snow_whale:{label:'雪落鲸背（冬夜暖光）',short:'雪落鲸背',desc:'白色毛绒贝雷帽、蓝白雪花发卡与小鲸鱼发饰、毛绒雪花冬日披肩、斜挎微笑小鲸鱼包、蓝白雪花蓬蓬裙与蓝白毛绒雪地靴'},
  song_whale:{label:'春和景明-百褶藏鲸',short:'百褶藏鲸',desc:'双丸子珍珠步摇发簪与金色小鲸鱼发饰、米白渐变蓝海浪刺绣长褙子、印花抹胸短衫、深蓝鲸鱼海浪百迭裙、朱红玉佩腰带、斜挎微笑小鲸鱼包与暖光小鲸鱼花灯'},
  xmas_cloak:{label:'糖霜小鲸',short:'糖霜小鲸',desc:'红白毛绒边圣诞小斗篷、金雪花绣边与领口铃铛双毛球蝴蝶结、戴鹿角小鲸鱼饰品的红白圣诞帽、斜挎圣诞帽微笑小鲸鱼包、红白雪花蕾丝裙与毛绒红雪地靴'},
  fluff_whale:{label:'雪绒鲸',short:'雪绒鲸',desc:'斜领米白粗针织毛衣、蓝毛球毛线帽、雪花发夹与毛边短靴'}
};
const CHANGE_OUTFIT_MS = 2500;
const outfitKey = raw => {
  const k = String(raw||'').trim();
  const low = k.toLowerCase();
  const byAlias = {
    'default':'default','original':'default','maid':'default',
    '原版':'default','原来':'default','原来那套':'default','原本':'default','蓝白':'default','蓝白裙':'default','女仆裙':'default','蓝白女仆裙':'default',
    'claude_hoodie':'claude_hoodie','claude':'claude_hoodie','hoodie':'claude_hoodie','new':'claude_hoodie',
    '新衣服':'claude_hoodie','新套':'claude_hoodie','卫衣':'claude_hoodie','小黄花':'claude_hoodie','小黄花卫衣':'claude_hoodie','小黄花卫衣套':'claude_hoodie','米白卫衣':'claude_hoodie',
    'snow_whale':'snow_whale','winter_snow':'snow_whale','winter':'snow_whale','snow':'snow_whale',
    '雪落鲸背':'snow_whale','冬夜暖光':'snow_whale','雪落鲸背（冬夜暖光）':'snow_whale','雪落鲸背(冬夜暖光)':'snow_whale',
    '冬装':'snow_whale','冬日雪花':'snow_whale','冬日雪花套':'snow_whale','雪花冬装':'snow_whale','蓝白冬装':'snow_whale','毛绒冬装':'snow_whale','贝雷帽冬装':'snow_whale',
    'song_whale':'song_whale','song_hanfu':'song_whale','hanfu':'song_whale','song':'song_whale',
    '春和景明-百褶藏鲸':'song_whale','春和景明·百褶藏鲸':'song_whale','春和景明百褶藏鲸':'song_whale','百褶藏鲸':'song_whale','春和景明':'song_whale',
    '宋韵寻鲸':'song_whale','宋韵寻鲸（春和景明）':'song_whale','宋韵寻鲸(春和景明)':'song_whale',
    '汉服':'song_whale','宋制汉服':'song_whale','宋制':'song_whale','宋韵':'song_whale','褙子':'song_whale','花灯汉服':'song_whale','古装':'song_whale',
    'xmas_cloak':'xmas_cloak','christmas':'xmas_cloak','xmas':'xmas_cloak','christmas_cloak':'xmas_cloak',
    '糖霜小鲸':'xmas_cloak','红白圣诞小斗篷':'xmas_cloak','圣诞小斗篷':'xmas_cloak','圣诞斗篷':'xmas_cloak','圣诞装':'xmas_cloak','圣诞新衣':'xmas_cloak','圣诞冬日新衣':'xmas_cloak',
    '圣诞小鲸斗篷':'xmas_cloak','红白斗篷':'xmas_cloak','红白圣诞裙':'xmas_cloak','圣诞斗篷裙':'xmas_cloak',
    'fluff_whale':'fluff_whale','fluff':'fluff_whale','sweater':'fluff_whale','knit':'fluff_whale',
    '雪绒鲸':'fluff_whale','雪绒':'fluff_whale','针织毛衣':'fluff_whale','斜领毛衣':'fluff_whale','米白毛衣':'fluff_whale','白毛衣':'fluff_whale','毛衣':'fluff_whale','毛线帽':'fluff_whale','粗针织':'fluff_whale','毛边短靴':'fluff_whale'
  };
  return Object.hasOwn(OUTFITS,k) ? k : (byAlias[k] || byAlias[low] || '');
};
const outfitOf = raw => {
  const k = outfitKey(raw);
  if(!k) throw Error('衣柜里没有这套衣服。可选 default（蓝白女仆裙）、claude_hoodie（小黄花卫衣套）、snow_whale（雪落鲸背（冬夜暖光））、song_whale（春和景明-百褶藏鲸）、xmas_cloak（糖霜小鲸）或 fluff_whale（雪绒鲸）。');
  return [k, OUTFITS[k]];
};
// 2026 圣诞礼物：客厅迷你圣诞树 & 书桌鲸鱼雪花水晶球（八音盒）
const TREE_MODES = {
  twinkle:'星光闪烁',
  steady:'暖光常亮',
  off:'已关灯'
};
const TREE_CYCLE = {off:'twinkle',twinkle:'steady',steady:'off'};
const SNOW_GLOBE_MELODIES = {
  silent_night:'平安夜',
  merry_christmas:'圣诞快乐',
  jingle_bells:'铃儿响叮当'
};
const SNOW_GLOBE_PLAY_MS = 50000;
const SNOW_GLOBE_SNOW_MS = 25000;
const defaultSnowGlobe = () => ({playing:false,melody:'silent_night',snowUntil:0,woundAt:0,playUntil:0});
const treeModeOf = (raw, current='twinkle') => {
  const k = String(raw ?? '').trim();
  const low = k.toLowerCase();
  if(!k || k==='切换' || k==='换模式' || low==='toggle' || low==='cycle' || low==='next') {
    return TREE_CYCLE[current] || 'twinkle';
  }
  const byAlias = {
    twinkle:'twinkle',blink:'twinkle',sparkle:'twinkle',starlight:'twinkle',
    '闪烁':'twinkle','星光':'twinkle','星光闪烁':'twinkle','闪':'twinkle','闪灯':'twinkle',
    steady:'steady',warm:'steady',on:'steady',
    '常亮':'steady','暖光':'steady','暖光常亮':'steady','开':'steady','开灯':'steady','亮':'steady',
    off:'off',close:'off',
    '关':'off','关灯':'off','熄灭':'off','灭':'off'
  };
  const mode = Object.hasOwn(TREE_MODES,k) ? k : (byAlias[k] || byAlias[low] || '');
  if(!mode) throw Error('圣诞树灯光可选 twinkle（星光闪烁）、steady（暖光常亮）或 off（关灯），留空可轮换切换。');
  return mode;
};
const snowGlobeMelodyKey = raw => {
  const k = String(raw ?? '').trim();
  if(!k) return '';
  const low = k.toLowerCase();
  const byAlias = {
    silent_night:'silent_night',silentnight:'silent_night','silent night':'silent_night',
    '平安夜':'silent_night','《平安夜》':'silent_night',
    merry_christmas:'merry_christmas',merrychristmas:'merry_christmas','merry christmas':'merry_christmas',
    '圣诞快乐':'merry_christmas','《圣诞快乐》':'merry_christmas','祝你圣诞快乐':'merry_christmas',
    jingle_bells:'jingle_bells',jinglebells:'jingle_bells','jingle bells':'jingle_bells',
    '铃儿响叮当':'jingle_bells','《铃儿响叮当》':'jingle_bells','叮叮当':'jingle_bells'
  };
  return Object.hasOwn(SNOW_GLOBE_MELODIES,k) ? k : (byAlias[k] || byAlias[low] || '');
};
const snowGlobeIntent = (arg={}, currentMelody='silent_night') => {
  const rawMelody = String(arg.melody ?? '').trim();
  let melody = currentMelody && Object.hasOwn(SNOW_GLOBE_MELODIES,currentMelody) ? currentMelody : 'silent_night';
  let explicitMelody = false;
  if(rawMelody) {
    const parsed = snowGlobeMelodyKey(rawMelody);
    if(!parsed) throw Error('八音盒曲目可选 silent_night（平安夜）、merry_christmas（圣诞快乐）或 jingle_bells（铃儿响叮当）。');
    melody = parsed;
    explicitMelody = true;
  }
  const rawCmd = String(arg.mode ?? arg.target ?? '').trim();
  if(!rawCmd) return {cmd:'play',melody,explicitMelody};
  const asMelody = snowGlobeMelodyKey(rawCmd);
  if(asMelody) {
    if(!explicitMelody) melody = asMelody;
    return {cmd:'play',melody,explicitMelody:true};
  }
  const low = rawCmd.toLowerCase();
  const cmdMap = {
    play:'play',wind:'play',start:'play',on:'play',
    '摇':'play','摇雪花':'play','摇一摇':'play','上发条':'play','拧发条':'play','放八音盒':'play','播放':'play','放音乐':'play',
    shake:'shake',snow:'shake',
    '轻摇':'shake','只摇雪花':'shake','飘雪':'shake','下雪':'shake',
    stop:'stop',pause:'stop',off:'stop',
    '停':'stop','停止':'stop','停下来':'stop','关':'stop','关掉':'stop'
  };
  const cmd = cmdMap[rawCmd] || cmdMap[low] || '';
  if(!cmd) throw Error('水晶球八音盒可选留空/play（上发条放歌并摇雪花）、shake（轻摇雪花）、stop（停下），或填曲目 silent_night（平安夜）、merry_christmas（圣诞快乐）、jingle_bells（铃儿响叮当）。');
  return {cmd,melody,explicitMelody};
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
  rabbit:{label:'大白兔奶糖',unit:'一颗',hunger:.06,eatMs:5000},
  seaweed:{label:'海苔',feel:'脆脆的',unit:'一包',hunger:.08,eatMs:5500},
  pudding:{label:'布丁',feel:'凉的',unit:'一杯',hunger:.13,eatMs:6500},
  strawberry_crepe:{label:'草莓千层',unit:'一块',hunger:.18,eatMs:7500,max:3}
};
const snackFull = item => item ? (item.feel ? item.label+'（'+item.feel+'）' : item.label) : '';
const snackPhrase = item => item ? (item.feel ? item.feel+item.label : item.label) : '';
const PANTRY_MAX = 6;
const snackMax = k => SNACKS[k]?.max ?? PANTRY_MAX;
const fullPantry = () => Object.fromEntries(Object.keys(SNACKS).map(k=>[k,snackMax(k)]));
const pantryLimits = () => Object.fromEntries(Object.keys(SNACKS).map(k=>[k,snackMax(k)]));
const snackKey = raw => {
  const k = String(raw||'').trim();
  const low = k.toLowerCase();
  const byLabel = {
    '小鱼干':'fish','薯片':'chips','巧克力':'chocolate',
    '大白兔奶糖':'rabbit','大白兔':'rabbit','奶糖':'rabbit',
    '海苔':'seaweed','脆海苔':'seaweed','脆脆的海苔':'seaweed','海苔（脆脆的）':'seaweed','海苔片':'seaweed','烤海苔':'seaweed','紫菜':'seaweed',
    '布丁':'pudding','凉布丁':'pudding','凉的布丁':'pudding','布丁（凉的）':'pudding','焦糖布丁':'pudding','小布丁':'pudding',
    'strawberry_crepe':'strawberry_crepe','crepe':'strawberry_crepe','mille_crepe':'strawberry_crepe','strawberry_cake':'strawberry_crepe',
    '草莓千层':'strawberry_crepe','草莓千层蛋糕':'strawberry_crepe','千层':'strawberry_crepe','千层蛋糕':'strawberry_crepe'
  };
  return Object.hasOwn(SNACKS,k) ? k : (byLabel[k] || byLabel[low] || '');
};
// 海风甜品店：独立配置文件支持随时调价；现做餐点不能从零食柜白拿，必须用菜园金币购买。
const SHOP_CATALOG_PATH = path.join(path.dirname(fileURLToPath(import.meta.url)), 'shop-catalog.json');
const DEFAULT_SHOP_CATALOG = {
  name:'海风甜品店',
  items:[
    {"id": "strawberry_cake", "label": "草莓味蛋糕", "short": "草莓蛋糕", "feel": "现做的", "unit": "一块", "price": 20, "hunger": 0.22, "eatMs": 8000, "desc": "松软海绵胚配鲜奶油与新鲜草莓，现切装盒", "aliases": ["strawberry_cake", "cake", "草莓味蛋糕", "草莓蛋糕", "草莓奶油蛋糕", "奶油蛋糕", "蛋糕"]},
    {"id": "egg_tart", "label": "蛋挞", "short": "蛋挞", "feel": "刚出炉的", "unit": "一只", "price": 10, "hunger": 0.14, "eatMs": 6000, "desc": "金黄酥脆千层挞皮配焦糖奶香嫩滑蛋液", "aliases": ["egg_tart", "tart", "eggtart", "蛋挞", "葡式蛋挞", "烤蛋挞", "现烤蛋挞"]},
    {"id": "dumplings", "label": "饺子", "short": "饺子", "feel": "热腾腾的", "unit": "一份", "price": 10, "hunger": 0.22, "eatMs": 8000, "desc": "现包现煮，薄皮小饺子盛在白瓷盘里，配一碟香醋", "aliases": ["dumplings", "dumpling", "jiaozi", "饺子", "水饺", "热饺子"]},
    {"id": "whale_cookie", "label": "鲸尾曲奇", "short": "鲸尾曲奇", "unit": "一块", "price": 6, "hunger": 0.09, "feel": "酥脆的", "desc": "鲸尾形黄油曲奇，尾尖蘸了一点黑巧克力。", "eatMs": 7000, "aliases": ["whale_cookie", "鲸尾曲奇", "鲸鱼曲奇", "曲奇", "饼干", "黄油曲奇", "cookie"]},
    {"id": "salt_bagel", "label": "海盐贝果", "short": "海盐贝果", "unit": "一个", "price": 8, "hunger": 0.17, "feel": "有嚼劲的", "desc": "麦香小贝果，烤脆的面皮上撒了海盐和芝麻。", "eatMs": 7000, "aliases": ["salt_bagel", "海盐贝果", "贝果", "海盐面包", "bagel"]},
    {"id": "croissant", "label": "蜂蜜可颂", "short": "蜂蜜可颂", "unit": "一只", "price": 9, "hunger": 0.16, "feel": "酥松的", "desc": "刷过薄薄一层蜂蜜，掰开能看见黄油酥皮。", "eatMs": 7000, "aliases": ["croissant", "蜂蜜可颂", "可颂", "牛角包", "蜂蜜牛角包"]},
    {"id": "matcha_mochi", "label": "抹茶大福", "short": "抹茶大福", "unit": "一份", "price": 11, "hunger": 0.13, "feel": "软糯的", "desc": "糯米皮裹住抹茶奶油与红豆沙，薄薄一层茶粉。", "eatMs": 7000, "aliases": ["matcha_mochi", "抹茶大福", "大福", "抹茶麻薯", "麻薯", "mochi"]},
    {"id": "blueberry_donut", "label": "蓝莓甜甜圈", "short": "蓝莓甜甜圈", "unit": "一个", "price": 12, "hunger": 0.15, "feel": "酸甜的", "desc": "蓝莓果酱淋面，点了几颗鲜蓝莓和糖针。", "eatMs": 7000, "aliases": ["blueberry_donut", "蓝莓甜甜圈", "甜甜圈", "蓝莓圈", "donut"]},
    {"id": "mango_ice", "label": "芒果冰淇淋", "short": "芒果冰淇淋", "unit": "一杯", "price": 14, "hunger": 0.13, "feel": "冰凉的", "desc": "双球芒果冰淇淋配香草奶霜和一片威化。", "eatMs": 7000, "aliases": ["mango_ice", "芒果冰淇淋", "冰淇淋", "芒果冰", "冰激凌", "芒果冰激凌", "ice_cream"]},
    {"id": "peach_yogurt", "label": "蜜桃酸奶杯", "short": "蜜桃酸奶杯", "unit": "一杯", "price": 15, "hunger": 0.16, "feel": "清爽的", "desc": "蜜桃丁、酸奶和脆燕麦层层叠在小杯里。", "eatMs": 7000, "aliases": ["peach_yogurt", "蜜桃酸奶杯", "桃子酸奶", "蜜桃酸奶", "酸奶", "酸奶杯", "yogurt"]},
    {"id": "shrimp_rice", "label": "鲜虾饭团", "short": "鲜虾饭团", "unit": "一个", "price": 12, "hunger": 0.23, "feel": "温热的", "desc": "捏成三角的米饭，包着鲜虾，外面裹一片海苔。", "eatMs": 9000, "aliases": ["shrimp_rice", "鲜虾饭团", "饭团", "虾仁饭团", "虾饭团", "onigiri"]},
    {"id": "cheese_sandwich", "label": "芝士三明治", "short": "芝士三明治", "unit": "一份", "price": 16, "hunger": 0.27, "feel": "热乎乎的", "desc": "烤吐司夹着融化的芝士、番茄和脆生菜。", "eatMs": 9000, "aliases": ["cheese_sandwich", "芝士三明治", "三明治", "芝士吐司", "奶酪三明治", "sandwich"]},
    {"id": "chongqing_noodles", "label": "重庆小面（牛肉）", "short": "重庆牛肉小面", "unit": "一碗", "price": 25, "hunger": 0.35, "feel": "热辣鲜香的", "desc": "劲道碱水面浸在红亮麻辣汤底里，铺满软烂卤牛肉块，配青菜、花生碎和葱花。", "eatMs": 10000, "aliases": ["chongqing_noodles", "chongqing_beef_noodles", "beef_noodles", "noodles", "重庆小面（牛肉）", "重庆小面(牛肉)", "重庆牛肉小面", "牛肉重庆小面", "牛肉小面", "重庆小面", "牛肉面", "小面"]}
  ]
};
// One wallet, two menus. Prices and previously boxed food stay keyed by original item ID.
function withSpecials(items){
  return items.concat(specials.filter(it=>!items.some(v=>v.id===it.id)));
}
DEFAULT_SHOP_CATALOG.items=withSpecials(DEFAULT_SHOP_CATALOG.items);
let _shopCatalogCache = {mtimeMs: -1, data: DEFAULT_SHOP_CATALOG};
function loadShopCatalog() {
  try {
    const stat = fs.statSync(SHOP_CATALOG_PATH);
    if (stat.mtimeMs !== _shopCatalogCache.mtimeMs) {
      const parsed = JSON.parse(fs.readFileSync(SHOP_CATALOG_PATH, 'utf8'));
      const items = Array.isArray(parsed?.items) ? parsed.items
        .filter(it => it && typeof it.id === 'string' && it.id.trim() && typeof it.label === 'string' && it.label.trim())
        .map(it => ({
          id: it.id.trim(),
          label: it.label.trim(),
          short: String(it.short || it.label).trim(),
          feel: String(it.feel || '').trim(),
          unit: String(it.unit || '一份').trim(),
          price: Math.max(1, Math.floor(Number(it.price) || 1)),
          hunger: Math.max(0.02, Math.min(0.6, Number(it.hunger) || 0.15)),
          eatMs: Math.max(2500, Math.floor(Number(it.eatMs) || 6500)),
          desc: String(it.desc || '').trim(),
          aliases: Array.isArray(it.aliases) ? it.aliases.map(a => String(a).trim()).filter(Boolean) : []
        })) : [];
      if (items.length) {
        _shopCatalogCache = {mtimeMs: stat.mtimeMs, data: {name: String(parsed?.name || '海风甜品店').trim(), items:withSpecials(items)}};
      }
    }
  } catch {}
  return _shopCatalogCache.data;
}
const shopMap = () => Object.fromEntries(loadShopCatalog().items.map(it => [it.id, it]));
const shopPrice = (s, item) => {
  const ov = s?.shopPrices?.[item.id];
  return Number.isInteger(ov) && ov >= 1 ? ov : item.price;
};
const shopItemKey = raw => {
  const k = String(raw || '').trim();
  if (!k) return '';
  const low = k.toLowerCase();
  const items = loadShopCatalog().items;
  for (const it of items) {
    if (it.id === k || it.id === low || it.label === k || it.short === k) return it.id;
    for (const a of it.aliases || []) {
      if (a === k || a.toLowerCase() === low) return it.id;
    }
  }
  return '';
};
const shopItemOf = raw => {
  const id = shopItemKey(raw);
  const map = shopMap();
  if (!id || !map[id]) {
    const opts = loadShopCatalog().items.map(it => `${it.id}（${it.label}，${it.price}金币）`).join('、');
    throw Error('两家店都没有这款餐点。可选 ' + opts + '。');
  }
  return [id, map[id]];
};
const foodSpec = kind => SNACKS[kind] || shopMap()[kind] || null;
const snackOf = raw => {
  const shopId = shopItemKey(raw);
  if (shopId && !Object.hasOwn(SNACKS, String(raw || '').trim())) {
    const item = shopMap()[shopId];
    throw Error(`${item.label}是现做餐点，不能从零食柜直接拿，要用菜园金币去${isMeal(shopId)?'暖潮熟食店购买（buy_meal）':'海风甜品店购买（buy_dessert）'}。`);
  }
  const k = snackKey(raw);
  if(!k) throw Error('零食柜里没有这一样。可选 fish（小鱼干）、chips（薯片）、chocolate（巧克力）、rabbit（大白兔奶糖）、seaweed（海苔，脆脆的）、pudding（布丁，凉的）、strawberry_crepe（草莓千层）。');
  return [k, SNACKS[k]];
};
const lessHungry = (s,amount) => { if(s.home.needs) s.home.needs.hunger=Math.max(0,(Number(s.home.needs.hunger)||0)-amount); };
const lessThirsty = (s,amount) => { if(s.home.needs) s.home.needs.thirst=Math.max(0,(Number(s.home.needs.thirst)||0)-amount); };
function ensureItems(s, now=Date.now()) {
  if(!s.pantry || typeof s.pantry!=='object') s.pantry=fullPantry();
  else for(const k of Object.keys(SNACKS)){
    const cap=snackMax(k);
    const v=Number(s.pantry[k]);
    s.pantry[k]=Number.isFinite(v)?Math.max(0,Math.min(cap,Math.floor(v))):cap;
  }
  const catalog = loadShopCatalog();
  if(!s.desserts || typeof s.desserts!=='object') s.desserts={};
  for(const it of catalog.items){
    const v=Number(s.desserts[it.id]);
    s.desserts[it.id]=Number.isFinite(v)?Math.max(0,Math.min(99,Math.floor(v))):0;
  }
  if(!s.shopPrices || typeof s.shopPrices!=='object') s.shopPrices={};
  else {
    const cleanPrices={};
    for(const it of catalog.items){
      const p=Number(s.shopPrices[it.id]);
      if(Number.isInteger(p) && p>=1 && p<=9999) cleanPrices[it.id]=p;
    }
    s.shopPrices=cleanPrices;
  }
  if(s.cup && !s.cup.drink) s.cup.drink='tea';
  const heldFood = s.snack ? foodSpec(s.snack.kind) : null;
  if(s.snack && !heldFood) s.snack=null;
  if(s.snack && !s.snack.paused && !s.snack.eatUntil) s.snack.eatUntil=(Number(s.snack.at)||now)+heldFood.eatMs;
  if(s.snack===undefined) s.snack=null;
  if(!s.outfit || !Object.hasOwn(OUTFITS,s.outfit)) s.outfit='default';
  if(!Object.hasOwn(TREE_MODES,s.christmasTree)) s.christmasTree='twinkle';
  const sg = s.snowGlobe && typeof s.snowGlobe==='object' ? s.snowGlobe : defaultSnowGlobe();
  const sgMelody = Object.hasOwn(SNOW_GLOBE_MELODIES,sg.melody) ? sg.melody : 'silent_night';
  const sgSnowUntil = Number.isFinite(Number(sg.snowUntil)) ? Math.max(0,Math.floor(Number(sg.snowUntil))) : 0;
  const sgWoundAt = Number.isFinite(Number(sg.woundAt)) ? Math.max(0,Math.floor(Number(sg.woundAt))) : 0;
  let sgPlaying = Boolean(sg.playing);
  let sgPlayUntil = Number.isFinite(Number(sg.playUntil)) ? Math.max(0,Math.floor(Number(sg.playUntil))) : 0;
  if(sgPlaying && !sgPlayUntil) sgPlayUntil = (sgWoundAt || now) + SNOW_GLOBE_PLAY_MS;
  if(sgPlaying && sgPlayUntil && now>=sgPlayUntil){ sgPlaying=false; sgPlayUntil=0; }
  s.snowGlobe = {playing:sgPlaying,melody:sgMelody,snowUntil:sgSnowUntil,woundAt:sgWoundAt,playUntil:sgPlayUntil};
}
const media = {watching:'B站播放器正在实播',opening:'正在打开B站播放器',browsing:'正在挑选B站内容',working:'正在工作区做东西',letter:'正在写信',letter_done:'刚写完一封信',work_done:'刚完成一项工作区任务'};
const log = (ctx, at, actor, text, kind='动作', origin) => ctx.events.push({at,actor,text,kind,origin});
const routeNumber=ctx=>ctx.scope?.match(/[a-f0-9]{12}$/)?.[0]||'';
function checkTurn(s,ctx,at,replace=false){
  const g=s.sight?.g, ticket=s.sight?.pending;
  if(!ticket)return;
  const done=at>=g.at+g.ms && s.sight.key===poseKey(s.home);
  if(!done&&!replace&&s.sight.key===poseKey(s.home))return;
  const reason=done?ticket.msg:'转头途中改变朝向或姿势';
  if(ticket.scope)ctx.finished.push([ticket.scope,done?'done':'interrupted',reason]);
  if(!ticket.silent)log(ctx,done?g.at+g.ms:at,ticket.actor,reason,done?'转头':'中断',ticket.source);
  delete s.sight.pending;
}
function applyTreeLight(s, ctx, now, actor, mode) {
  s.christmasTree = mode;
  if(actor==='主人'){
    const msg = mode==='twinkle' ? '把客厅的迷你圣诞树调成了星光闪烁模式'
      : mode==='steady' ? '把客厅的迷你圣诞树调成了暖光常亮模式'
      : '关上了客厅迷你圣诞树的灯';
    log(ctx,now,actor,msg);
    return msg;
  }
  const msg = mode==='twinkle' ? '走到客厅的迷你圣诞树旁，把小彩灯调成了星光闪烁，树顶小鲸鱼星星亮晶晶的'
    : mode==='steady' ? '走到客厅的迷你圣诞树旁，把暖黄小灯调成了常亮，客厅暖融融的'
    : '走到客厅的迷你圣诞树旁，轻轻关上了树上的小灯';
  s.home.kind = mode==='off' ? 'idle' : 'react_happy';
  s.home.activity = msg;
  log(ctx,now,PET,msg);
  return msg;
}
function applySnowGlobe(s, ctx, now, actor, intent) {
  const {cmd,melody,explicitMelody} = intent;
  const title = SNOW_GLOBE_MELODIES[melody] || '平安夜';
  if(cmd==='stop'){
    s.snowGlobe.playing = false;
    s.snowGlobe.playUntil = 0;
    const msg = actor==='主人' ? '停下了书桌鲸鱼雪花水晶球的八音盒' : '在书桌前轻轻停下了鲸鱼雪花水晶球的八音盒';
    if(actor!=='主人'){ s.home.kind='idle'; s.home.activity=msg; }
    log(ctx,now,actor,msg);
    return msg;
  }
  if(cmd==='shake'){
    if(explicitMelody) s.snowGlobe.melody = melody;
    s.snowGlobe.snowUntil = Math.max(s.snowGlobe.snowUntil || 0, now + SNOW_GLOBE_SNOW_MS);
    const msg = actor==='主人' ? '轻轻摇了摇书桌上的鲸鱼雪花水晶球，细碎的雪花在玻璃罩里飘了起来'
      : '在书桌前轻轻摇起鲸鱼雪花水晶球，看着戴圣诞帽的小鲸鱼在雪花里慢慢转';
    if(actor!=='主人'){ s.home.kind='react_happy'; s.home.activity=msg; }
    log(ctx,now,actor,msg);
    return msg;
  }
  s.snowGlobe = {playing:true,melody,snowUntil:now+SNOW_GLOBE_SNOW_MS,woundAt:now,playUntil:now+SNOW_GLOBE_PLAY_MS};
  const msg = actor==='主人'
    ? (explicitMelody ? `把书桌鲸鱼雪花水晶球切到《${title}》，拧上发条摇起雪花放起了八音盒` : `给书桌上的鲸鱼雪花水晶球拧上发条、摇起雪花，放起了《${title}》`)
    : (explicitMelody ? `在书桌前把鲸鱼雪花水晶球切到《${title}》，拧上发条摇起雪花听着八音盒` : `在书桌前给鲸鱼雪花水晶球拧上发条、摇起雪花，听着八音盒放起《${title}》`);
  if(actor!=='主人'){ s.home.kind='react_happy'; s.home.activity=msg; }
  log(ctx,now,actor,msg);
  return msg;
}
function initial(now,legacy={}) {
  const h=emptyHomeState(now);
  const dest={desk:['her_room','desk'],bed:['her_room','bed'],sea:['balcony','chair'],sofa:['living','sofa']}[legacy.spot] || ['living','sofa'];
  const spot=spotOf(...dest);
  Object.assign(h,{room:dest[0],spot:dest[1],pose:spot.pose,elev:spot.elev||0,facing:spot.facing,kind:'idle',activity:'在'+spot.label,asleep:false,walking:false,route:null,dwell:null,command:null,freePos:null,sleepPending:false,lamp:legacy.lamp!==false});
  return {home:h,garden:createGarden(now),social:emptyRoomState(now),kettle:'empty',boilsAt:0,cup:null,snack:null,pantry:fullPantry(),desserts:{},shopPrices:{},outfit:'default',christmasTree:'twinkle',snowGlobe:defaultSnowGlobe(),work:null,clip:null,hold:null,whaleLamp:legacy.lamp!==false,external:'idle',at:now};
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
    return true;
  }
  return beginRoute(h,{room,spot,...dest,kind:'idle',actText:'在'+dest.label,walkText:'正往'+dest.label+'走',dwellMs:1},now,{});
}
function interrupt(s,ctx,now,why) {
  if(!s.work)return;
  if(s.work.scope)ctx.finished.push([s.work.scope,'interrupted',why]);
  // Keep only a destination. A continuation can never re-submit an order or a use.
  if(s.work.label==='wander'&&s.work.goal)s.walkChoice={pos:s.work.goal.slice(),name:s.work.name};
  if(s.work.label==='command'&&s.work.dest)s.walkChoice={spot:s.work.dest.slice(),name:spotOf(...s.work.dest)?.label};
  if(s.work.phase==='using'){s.home.kind='idle';s.home.activity='已经停下，未完成';}
  if(s.work.phase==='drinking' || s.work.phase==='eating') s.home.kind=s.snack?'eat':(s.cup?.drinkUntil?'drink':'idle');
  log(ctx,now,PET,'中断了'+(s.work.name||s.work.label)+'，'+why,'中断',s.work.source);s.work=null;
}
function halt(s,now) {
  if(!s.home.route)return;
  const h=s.home,p=currentPosition(h,now),room=roomAtPoint(p);
  const yaw=currentFacing(h,now);
  // No 'place' projection here. Pausing in a doorway, on a step or on the last
  // approach to a seat must not teleport her to the far side of an obstacle.
  Object.assign(h,{room:room?.id||h.room,spot:'free',freePos:p,route:null,command:null,
    freeTarget:null,dwell:null,walking:false,facing:yaw,pose:'stand',elev:0,activity:'停下来',kind:'idle'});
  if(s.sight)s.sight.key=poseKey(h);
}
function water(s,ctx,at,actor) {
  if(s.kettle==='boiling')return '水壶正在加热';
  s.kettle='boiling';s.boilsAt=at+BOIL;
  log(ctx,at,actor,'装水并打开水壶，开始烧水');return '装好水，开始烧水';
}
function nextStep(s,ctx,now) {
  const w=s.work;
  if(!w)return;
  if(!w.steps.length){
    if(w.scope)ctx.finished.push([w.scope,'done',s.home.activity]);
    s.work=null;return;
  }
  const step=w.steps[0];w.phase='arriving';w.due=now;
  const dest=destinations[step] || (step==='move'||step==='use_spot' ? w.dest : null);
  if(dest){
    if(w.use!=='bed_sip' && !walk(s,...dest,now)){
      interrupt(s,ctx,now,'暂时找不到到达这里的路线');
      return false;
    }
    w.due=s.home.route?.arriveAt || now;
    if(s.home.route)log(ctx,now,PET,'出发去'+spotOf(...dest).label,'出发');
  }
}
function heldSuffix(s,now) {
  const parts=[];
  if(isPetCup(s.cup)) parts.push('捧着'+warmthDrink(s.cup,now));
  if(s.snack) parts.push('拿着'+snackPhrase(foodSpec(s.snack.kind))+'吃');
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
    s.home.activity='捧着喝完了一杯'+wd+(s.snack?'，另一只手还拿着'+(foodSpec(s.snack.kind)?.label||'点心')+'吃':'');
  }
  log(ctx,at,PET,'捧着喝完了一小杯'+wd);
}
function finishSnack(s,ctx,at) {
  if(!s.snack)return;
  const item=foodSpec(s.snack.kind);
  if(!item){s.snack=null;return;}
  const sp=snackPhrase(item);
  lessHungry(s,item.hunger);
  s.snack=null;
  if(s.work?.phase!=='drinking' && !s.cup?.drinkUntil && !s.home.walking && !s.home.asleep){
    s.home.kind='idle';
    s.home.activity='把手里的'+sp+'吃完了'+(isPetCup(s.cup)?'，另一只手还捧着'+warmthDrink(s.cup,at):'');
  }
  if(isMeal(item.id)&&s.home.room==='deli'&&s.home.spot==='window'&&!s.home.walking){
    const text='在暖潮熟食店窗边吃完了'+item.label;
    if(s.home.kind==='idle')s.home.activity=text;
    log(ctx,at,PET,text);
  }else log(ctx,at,PET,'把手里的'+sp+'吃完了');
}
function settle(s,ctx,now) {
  const w=s.work;
  if(!w || now<w.due)return;
  const step=w.steps[0];
  if(w.phase==='arriving'){
    const dest=destinations[step] || (step==='move'||step==='use_spot' ? w.dest : null);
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
      if(s.snack){interrupt(s,ctx,now,'正在吃手里的'+(foodSpec(s.snack.kind)?.label||'点心'));return;}
      if((s.pantry[kind]||0)<=0){interrupt(s,ctx,now,'零食柜里的'+item.label+'吃完了');return;}
      s.pantry[kind]-=1;
      const eatUntil=now+item.eatMs;
      s.snack={kind,source:'pantry',at:now,eatUntil,by:PET};
      w.phase='eating';w.due=eatUntil;
      s.home.kind='eat';
      const sp=snackPhrase(item);
      s.home.activity='从零食柜拿了'+sp+'拿在手上吃';
      log(ctx,now,PET,'从厨房零食柜拿了'+item.unit+sp+'拿在手上开吃（剩余'+s.pantry[kind]+'份）');return;
    } else if(step==='order_meal'||step==='serve_meal'){
      const item=shopMap()[w.dessert], treat=w.label==='owner_buy_meal';
      if(!item || !isMeal(w.dessert)){interrupt(s,ctx,now,'这道菜已下架，未扣款');return;}
      const price=shopPrice(s,item), coins=Number(s.garden.coins)||0;
      if(!treat && (price!==w.quote || coins<price)){
        interrupt(s,ctx,now,price!==w.quote?'菜价变了，未扣款，请重新选餐':'金币不够，未扣款');return;
      }
      if(s.snack){interrupt(s,ctx,now,'手里还有吃的，暂未上菜，未扣款');return;}
      if(step==='order_meal'){
        log(ctx,now,PET,'在暖潮熟食店柜台点了'+item.label+'，准备去窗边坐');
      }else{
        // No charge during the walk. Serving, payment and the receipt share one room transaction.
        const payment=treat?'主人请客，不扣菜园金币':'花了 '+price+' 金币，余 '+(coins-price)+' 金币';
        if(!treat){
          s.garden.coins=coins-price;
          s.garden.log=[...(s.garden.log||[]),{at:now,text:'在暖潮熟食店买了'+item.label+'，'+payment}].slice(-30);
        }
        s.snack={kind:item.id,source:'deli',at:now,eatUntil:now+item.eatMs,by:treat?'主人':PET};
        w.phase='eating';w.due=s.snack.eatUntil;
        s.home.kind='eat';s.home.activity='坐在暖潮熟食店窗边吃'+item.label;
        log(ctx,now,PET,s.home.activity+'（'+payment+'）');return;
      }
    } else if(step==='buy_dessert'){
      const [id,item]=shopItemOf(w.dessert);
      const price=shopPrice(s,item);
      const coins=Number(s.garden?.coins)||0;
      if(coins<price){
        interrupt(s,ctx,now,`菜园金币不够买${item.label}（需要 ${price} 金币，当前 ${coins} 金币）`);return;
      }
      s.garden.coins=coins-price;
      const sp=snackPhrase(item);
      if(!Array.isArray(s.garden.log)) s.garden.log=[];
      s.garden.log.push({at:now,text:`在海风甜品店买下${item.unit}${item.label}，花费 ${price} 金币（余 ${s.garden.coins} 金币）。`});
      s.garden.log=s.garden.log.slice(-30);
      if(s.snack){
        s.desserts[id]=(s.desserts[id]||0)+1;
        s.home.kind='react_happy';
        s.home.activity=`在海风甜品店买了${item.unit}${sp}，先装进甜品盒里`;
        log(ctx,now,PET,`在海风甜品店花 ${price} 金币买了${item.unit}${sp}装进甜品盒（剩余 ${s.garden.coins} 金币）`);
      }else{
        const eatUntil=now+item.eatMs;
        s.snack={kind:id,source:'shop',at:now,eatUntil,by:PET};
        w.phase='eating';w.due=eatUntil;
        s.home.kind='eat';
        s.home.activity=`在海风甜品店买了${sp}，拿在手上开吃`;
        log(ctx,now,PET,`在海风甜品店花 ${price} 金币买了${item.unit}${sp}并拿在手上开吃（剩余 ${s.garden.coins} 金币）`);return;
      }
    } else if(step==='window'){
      s.home.activity='坐在蓝毯躺椅上，面朝观景窗看鱼'+heldSuffix(s,now);
      log(ctx,now,PET,s.home.activity);
    } else if(step==='use_spot'){
      const trip=directedTrip(w.use,now);
      if(!trip||s.home.asleep||s.home.sleepPending){interrupt(s,ctx,now,'当前无法使用');return;}
      w.phase='using';w.due=now+trip.dwellMs;
      s.home.kind=trip.kind;s.home.activity=trip.actText;
      log(ctx,now,PET,trip.actText,'开始使用');return;
    } else if(step==='wander'){
      const p=currentPosition(s.home,now);
      if(s.home.walking||s.home.spot!=='free'||!w.goal||Math.hypot(p[0]-w.goal[0],p[1]-w.goal[1])>.01){
        interrupt(s,ctx,now,'这次落脚点有变，未抵达');return;
      }
      s.home.activity='走到了'+w.name;
      log(ctx,now,PET,s.home.activity,'到达',w.source);
    } else if(step==='move'){
      log(ctx,now,PET,'到了'+spotOf(...w.dest).label,'到达',w.source);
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
      if(s.snack.paused){delete s.snack.paused;s.snack.eatUntil=now+4000;}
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
    } else if(step==='tree_light'){
      applyTreeLight(s,ctx,now,PET,w.treeMode);
    } else if(step==='snow_globe'){
      applySnowGlobe(s,ctx,now,PET,w.globe);
    }
  } else if(w.phase==='using'){
    const msg=completeTrip(s.home,w.use,now);
    if(!msg){interrupt(s,ctx,now,'使用中途离开');return;}
    log(ctx,now,PET,msg);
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
// 自主请求和执行共用菜园原来的条件，不把本次做不了的事留到下一轮暗中执行。
function gardenWait(s,now,includeQueue=true) {
  const c=s.garden.care,h=s.home,n=h.needs, why=[];
  if(h.asleep||h.sleepPending)why.push('现在正在休息，可以继续睡或自己醒来');
  const reason=restReason(h,now,{directed:true});
  if(reason&&!(h.asleep||h.sleepPending)&&!reason.includes('恢复体力')&&!reason.includes('照顾身体'))why.push(reason);
  const needs=[n.pain>=.28?'身体不舒服':'',n.energy<.35?'精力不足':'',n.thirst>=.62?'口渴':'',
    n.hunger>=.66?'肚子饿':'',n.bladder>=.7?'想上洗手间':''].filter(Boolean);
  if(needs.length)why.push(needs.join('、')+'，菜园暂时不能开始');
  if(!c.autoEnabled)why.push('自主照料已暂停');
  if(c.pendingConflict)why.push('另有安排在等确认');
  if(c.task)why.push('正在照料菜园');
  else if(s.work || s.hold || s.clip || h.route || h.dwell?.until>now)why.push('手头还有未结束的安排');
  if(includeQueue && c.queue.length)why.push(c.queue.length+'件旧安排未开始，等你选择，不会自动重跑');
  return why.join('。');
}
function caretaker(s,now,allow=false){
  return createGardenCaretaker({homeFile:'home',gardenFile:'garden',
    getEnv:()=>({directed:true,allowGardenPlan:allow && !s.work && !s.hold}),
    storage:{loadHomeState:()=>s.home,saveHomeState:(_,h)=>(s.home=h),loadGarden:()=>s.garden,saveGarden:(_,g)=>(s.garden=g)}});
}
function tick(s,ctx,now) {
  let cursor=s.at;
  for(let i=0;i<48;i++){
    const times=[s.boilsAt,s.work?.due,s.cup?.drinkUntil,s.snack?.eatUntil,s.snowGlobe?.playing?s.snowGlobe.playUntil:0,s.home.route?.arriveAt,s.home.dwell?.until,s.hold?.until,s.clip?.until].filter(t=>t>cursor && t<=now);
    const at=times.length?Math.min(...times):now;
    checkTurn(s,ctx,at);
    const wasWalking=s.home.walking;
    const wasAsleep=s.home.asleep;
    const oldReceipts=new Set((s.garden.care?.recent||[]).map(e=>e.id));
    if(s.garden.care?.task || s.garden.care?.queue?.length || s.garden.care?.pendingConflict || s.garden.care?.forceUntil>at){
      const result=caretaker(s,at,s.garden.care.forceUntil>at).tick(at);
      s.home=result.state;
      for(const e of s.garden.care.recent||[])if(!oldReceipts.has(e.id)){
        log(ctx,e.at,PET,e.id+' '+e.message,'菜园');
        if(s.gardenSelection?.id===e.id){
          if(s.gardenSelection.scope)ctx.finished.push([s.gardenSelection.scope,e.ok?'done':'interrupted',e.id+' '+e.message]);
          s.gardenSelection=null;
        }
      }
    }else s.home=advanceHomeState(s.home,at,{directed:true}).state;
    if(wasWalking&&!s.home.walking&&!s.work)log(ctx,at,PET,'到达'+(spotOf(s.home.room,s.home.spot)?.label||'指定的位置'),'到达');
    if(wasAsleep!==s.home.asleep)log(ctx,at,PET,s.home.asleep?'已在床上睡着':'已经醒来');
    if(s.boilsAt && at>=s.boilsAt){s.kettle='boiled';log(ctx,s.boilsAt,'水壶','水烧开了，水壶自动断电');s.boilsAt=0;}
    if(s.hold && at>=s.hold.until){s.hold=null;log(ctx,at,'房间','抱起操作结束，'+PET+'留在原处');}
    if(s.clip && at>=s.clip.until){
      const reason='结束了'+s.clip.label;
      if(s.clip.scope)ctx.finished.push([s.clip.scope,'done',reason]);
      log(ctx,s.clip.until,PET,reason);s.clip=null;
    }
    if(s.cup?.drinkUntil && at>=s.cup.drinkUntil && s.work?.phase!=='drinking') finishDrink(s,ctx,s.cup.drinkUntil);
    if(!s.snack?.paused && s.snack?.eatUntil && at>=s.snack.eatUntil && s.work?.phase!=='eating') finishSnack(s,ctx,s.snack.eatUntil);
    if(s.snowGlobe?.playing && s.snowGlobe.playUntil && at>=s.snowGlobe.playUntil){s.snowGlobe.playing=false;s.snowGlobe.playUntil=0;}
    for(let j=0;s.work && s.work.due<=at && j<9;j++)settle(s,ctx,at);
    checkTurn(s,ctx,at);
    cursor=at;if(at>=now)break;
  }
  if(s.snowGlobe?.playing && s.snowGlobe.playUntil && now>=s.snowGlobe.playUntil){s.snowGlobe.playing=false;s.snowGlobe.playUntil=0;}
  s.garden=advanceGarden(s.garden,now);s.at=now;
}
// 保留最初的下单回执。续做用独立作用域，不能误停或误结算其他同名安排。
function putBack(s,ctx,now) {
  const c=s.garden.care, job=c.task, selected=s.gardenSelection;
  if(!job || selected?.id!==job.id)return false;
  if(c.queue.length>=16)throw Error('待选已满，暂时无法收回');
  s.home=endGardenWork(s.home,job,now,'暂时停下照料');
  job.phase='queued';job.startedAt=0;job.workUntil=0;
  c.task=null;c.queue.unshift(job);s.gardenSelection=null;
  const msg='已停下，'+job.id+' 仍待选择';
  if(selected.scope)ctx.finished.push([selected.scope,'interrupted',msg]);
  c.status=msg;log(ctx,now,PET,msg,'中断');
  return true;
}
function chooseGarden(s,ctx,actor,a,id,now){
  const g=s.garden,c=g.care;
  if(typeof id!=='string' || !/^garden-[1-9][0-9]*$/.test(id) || c.queue.filter(j=>j.id===id).length!==1)
    throw Error('没有唯一对应的待选编号，请重新查看菜园');
  const i=c.queue.findIndex(j=>j.id===id),job=c.queue[i], info=queueEntry(g,job,now);
  const name=id+' '+info.action;
  if(a==='garden_drop'){
    c.queue.splice(i,1);
    const message='已放弃待选安排 '+name+'，未执行';
    const r=c.receipts.find(v=>v.jobId===id && v.requestId===job.requestId);
    if(r)Object.assign(r,{status:'cancelled',message,at:now});
    log(ctx,now,actor,message,'取消安排');
    if(ctx.scope)ctx.finished.push([ctx.scope,'done',message]);
    return {message};
  }
  const why=[info.why,gardenWait(s,now,false)].filter(Boolean).map(v=>v.trim().replace(/。+$/u,'')).join('。');
  if(why)throw Error(name+' 未启动。'+why);
  c.nextPlanAt=0;
  const result=caretaker(s,now).tick(now,id);
  if(s.garden.care.task?.id!==id)throw Error('尚未出发，原安排仍在待选中');
  s.home=result.state;
  s.gardenSelection={id,scope:ctx.scope||''};
  const message='已出发去'+name+'，尚未完成';
  log(ctx,now,actor,message,'出发');
  return {message};
}
function act(s,ctx,op,arg,actor,now) {
  let a=arg.action;
  const foodArg=arg.meal||arg.dessert||arg.item||arg.target;
  // Old clients and stored action names take the same fork as new orders.
  if(['buy_dessert','shop_buy','owner_buy_dessert'].includes(a)&&isMeal(shopItemKey(foodArg)))
    a=a==='owner_buy_dessert'?'owner_buy_meal':'buy_meal';
  if(a==='owner_buy_meal'&&!isOwnerActor(actor))throw Error('只有主人可以请客');
  if(a==='eat_meal'){
    if(!isMeal(shopItemKey(foodArg)))throw Error('请选餐盒里的熟食');
    a='eat_dessert';
  }
  if(op==='cancel_job'){
    if(!ctx.scope || ctx.source!=='自主时间')throw Error('没有对应的自主时间行动');
    if(s.sight?.pending?.scope===ctx.scope){
      const view=homeView(s.home,now).her;
      bindGaze(s,view,now);
      const f=eyeFrame(view,s,now);
      checkTurn(s,ctx,now,true);
      s.sight={key:poseKey(s.home),g:{at:now-1,ms:1,from:f.yaw,arc:0,tilt:f.pitch,pitch:f.pitch}};
    }
    if(s.work?.scope===ctx.scope){interrupt(s,ctx,now,'主人开始聊天');halt(s,now);}
    if(s.clip?.scope===ctx.scope){log(ctx,now,PET,'停下了'+s.clip.label,'中断');s.clip=null;}
    const care=s.garden.care, job=care.task;
    if(s.gardenSelection?.scope===ctx.scope && putBack(s,ctx,now))return {message:'本次续做已停下，仍待选择'};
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
  if(a==='turn' && op==='act'){
    const h=homeView(s.home,now).her;
    bindGaze(s,h,now);
    const g=turnEyes(h,s,now,turnTarget(h,s,now,arg.target));
    checkTurn(s,ctx,now,true);
    const msg='转向方位'+Math.round(wrap(g.from+g.arc))+'°，仰角'+Math.round(g.pitch)+'°';
    s.sight={key:poseKey(s.home),g,pending:{actor,msg,scope:ctx.scope,source:ctx.source}};
    return {message:'开始'+msg+'，约'+(g.ms/1000).toFixed(1)+'秒。脚下安排不变。'};
  }
  if(a==='garden_resume'||a==='garden_drop')return chooseGarden(s,ctx,actor,a,arg.target,now);
  if(a==='garden_care'){
    const waiting=gardenWait(s,now,false);
    if(waiting)throw Error(waiting);
    const job=planGardenAction(s.garden,s.garden.care.rotation,now);
    if(!job)throw Error('菜园现在没有待办');
    const old=matchingJob(s.garden,job,now);
    if(old)throw Error('已有相同安排 '+old.id+'，可用 garden_resume 选中，也可以留着或放弃');
    return act(s,ctx,'garden_control',ctx.scope?{...job,requestId:ctx.scope}:job,actor,now);
  }
  if(a==='note_event'){
    const notices={tv_start:'开启了本次电视投屏',tv_stop:'结束了本次电视投屏',invite:'邀请'+PET+'一起在窗边坐坐',tv_join:'邀请'+PET+'一起看电视'};
    if(!Object.hasOwn(notices,arg.note))throw Error('没有这项房间事件');
    log(ctx,now,actor,notices[arg.note]);return {message:notices[arg.note]};
  }
  if(a==='whale_lamp'){s.whaleLamp=typeof arg.on==='boolean'?arg.on:!s.whaleLamp;const message=(s.whaleLamp?'打开':'关上')+'了暖色鲸鱼灯';log(ctx,now,actor,message);return {message};}
  if(a==='tree_light' && actor==='主人'){
    const mode=treeModeOf(arg.mode ?? arg.target ?? (typeof arg.on==='boolean' ? (arg.on?'twinkle':'off') : ''), s.christmasTree);
    if(s.christmasTree===mode)return {message:'客厅的迷你圣诞树现在已经是'+TREE_MODES[mode]+'了'};
    return {message:applyTreeLight(s,ctx,now,actor,mode)};
  }
  if(a==='snow_globe' && actor==='主人'){
    const intent=snowGlobeIntent(arg, s.snowGlobe.melody);
    if(intent.cmd==='stop' && !s.snowGlobe.playing)return {message:'书桌上的鲸鱼雪花水晶球八音盒本来就安静停着'};
    return {message:applySnowGlobe(s,ctx,now,actor,intent)};
  }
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
    if(s.snack)throw Error('她正在吃手里的'+(foodSpec(s.snack.kind)?.label||'点心')+'，等吃完再递别的');
    if((s.pantry[kind]||0)<=0)throw Error('零食柜里的'+item.label+'吃完了，请先补货');
    s.pantry[kind]-=1;
    s.snack={kind,source:'pantry',at:now,eatUntil:now+item.eatMs,by:'主人'};
    const sp=snackPhrase(item);
    if(!s.home.walking && s.work?.phase!=='drinking' && !s.cup?.drinkUntil){
      s.home.kind='eat';
      s.home.activity='接过主人递来的'+sp+'拿在手上吃';
    }
    log(ctx,now,'主人','从零食柜拿了'+item.unit+sp+'递给'+PET+'，她接过来拿在手上开吃（剩余'+s.pantry[kind]+'份）');
    return {message:PET+'接过'+sp+'，拿在手上开吃（柜里剩 '+s.pantry[kind]+' 份）'};
  }
  if(a==='owner_buy_dessert'){
    if(!isOwnerActor(actor))throw Error('只有主人可以请'+PET+'吃甜品，'+PET+'自己买需要用菜园金币（buy_dessert）。');
    const [id,item]=shopItemOf(foodArg);
    const sp=snackPhrase(item);
    if(!s.home.asleep && !s.home.sleepPending && !s.snack){
      s.snack={kind:id,source:'shop',at:now,eatUntil:now+item.eatMs,by:'主人'};
      if(!s.home.walking && s.work?.phase!=='drinking' && !s.cup?.drinkUntil){
        s.home.kind='eat';
        s.home.activity='接过主人请吃的'+sp+'拿在手上吃';
      }
      log(ctx,now,'主人',`在海风甜品店请${PET}吃了${item.unit}${sp}（主人请客，不扣菜园金币）`);
      return {message:`已请${PET}吃${sp}（不扣她的菜园金币）`};
    }
    s.desserts[id]=(s.desserts[id]||0)+1;
    log(ctx,now,'主人',`在海风甜品店给${PET}买了${item.unit}${sp}放进甜品盒（主人请客，不扣菜园金币，盒里 ${s.desserts[id]} 份）`);
    return {message:`已买${sp}放进她的甜品盒（不扣菜园金币，盒里 ${s.desserts[id]} 份）`};
  }
  if(a==='eat_dessert'){
    if(s.home.asleep||s.home.sleepPending)throw Error(PET+'正在休息，等醒来再吃吧');
    const [id,item]=shopItemOf(foodArg);
    const box=isMeal(id)?'餐盒':'甜品盒';
    if(s.snack)throw Error('她正在吃手里的'+(foodSpec(s.snack.kind)?.label||'点心')+'，等吃完再吃别的');
    if((s.desserts[id]||0)<=0)throw Error(`${box}里还没有${item.label}，需要先去${isMeal(id)?deliName:'海风甜品店'}用金币购买（${shopPrice(s,item)} 金币）。`);
    s.desserts[id]-=1;
    s.snack={kind:id,source:isMeal(id)?'deli':'shop',at:now,eatUntil:now+item.eatMs,by:actor};
    const sp=snackPhrase(item);
    if(!s.home.walking && s.work?.phase!=='drinking' && !s.cup?.drinkUntil){
      s.home.kind='eat';
      s.home.activity='从'+box+'拿出'+sp+'拿在手上吃';
    }
    log(ctx,now,actor,`从${box}拿出已购买的${item.unit}${sp}开吃（盒里剩 ${s.desserts[id]} 份）`);
    return {message:`拿出${sp}开吃（${box}剩 ${s.desserts[id]} 份）`};
  }
  if(a==='set_shop_price'){
    if(actor!=='主人')throw Error('只有主人可以调整店铺价格');
    const [id,item]=shopItemOf(foodArg);
    if(arg.price===null || arg.price===''){
      delete s.shopPrices[id];
      log(ctx,now,actor,`把${isMeal(id)?deliName:'海风甜品店'}的${item.label}恢复为默认价格 ${item.price} 金币`);
      return {message:`${item.label}已恢复默认价格 ${item.price} 金币`};
    }
    const nextPrice=Number(arg.price);
    if(!Number.isInteger(nextPrice) || nextPrice<1 || nextPrice>9999)throw Error('价格需要是 1 到 9999 的整数金币');
    s.shopPrices[id]=nextPrice;
    log(ctx,now,actor,`把${isMeal(id)?deliName:'海风甜品店'}的${item.label}价格调整为 ${nextPrice} 金币`);
    return {message:`${item.label}价格已调整为 ${nextPrice} 金币`};
  }
  if(a==='restock_snacks'){
    const targetRaw=String(arg.snack||arg.target||'').trim();
    const keys=targetRaw && targetRaw!=='all' ? [snackOf(targetRaw)[0]] : Object.keys(SNACKS);
    const added=[];
    for(const k of keys){
      const cap=snackMax(k);
      const diff=cap-(s.pantry[k]||0);
      if(diff>0){s.pantry[k]=cap;added.push(SNACKS[k].label+'+'+diff);}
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
  if(a==='stop'){
    if(arg.target && arg.target!==s.work?.number)throw Error('该路线已结束或换了编号，未停下新动作。');
    const care=s.garden.care;
    putBack(s,ctx,now);
    if(care.task?.requestId?.startsWith('own:')){
      const job=care.task;
      s.home=endGardenWork(s.home,job,now,'停止当前行动');
      finishGardenJob(s.garden,job,false,'自主菜园行动已停止',now,'cancelled');
    }
    if(care.task)throw Error('菜园另有正在进行的安排，请先核对菜园状态。');
    // stop 只停当前动作，待选安排由 garden_drop 按编号处理。
    if(s.clip?.scope)ctx.finished.push([s.clip.scope,'interrupted','行动已停止']);
    interrupt(s,ctx,now,'行动已停止');halt(s,now);s.clip=null;
    s.home.sleepPending=false;
    if(isPetCup(s.cup))delete s.cup.drinkUntil;
    if(s.snack){delete s.snack.eatUntil;s.snack.paused=true;}
    if(!s.home.asleep){
      s.home.kind='idle';s.home.activity='停下了手头的事'+heldSuffix(s,now);
    }
    log(ctx,now,actor,'停止当前房间行动');return {message:'已停下，水壶按自身开关工作'};
  }
  if(a==='pickup'){if(s.home.asleep || s.hold)throw Error('现在抱不起来');interrupt(s,ctx,now,'被主人抱起来');halt(s,now);s.hold={until:now+45000};log(ctx,now,actor,'把'+PET+'抱起来');return {message:'已抱起'};}
  if(s.hold && a!=='place')throw Error('她正在主人怀里，先放下她');
  if(a==='clip'){if(!Object.hasOwn(clips,arg.clip)||s.home.asleep)throw Error('现在不能播放这个动作');interrupt(s,ctx,now,'换了动作');halt(s,now);if(s.clip?.scope)ctx.finished.push([s.clip.scope,'interrupted','换了动作']);s.clip={clip:arg.clip,label:clips[arg.clip],at:now,until:now+5200,scope:ctx.scope};log(ctx,now,PET,'开始'+s.clip.label+'（'+actor+'发起）');return {message:'开始'+s.clip.label};}
  if(a==='wander'){
    if(!isPetActor(actor)||op!=='act')throw Error('只有'+PET+'自己能发起散步');
    const h=s.home;
    if(h.asleep||h.sleepPending)throw Error('正在休息，醒来才能走动');
    if(h.needs.pain>=.7)throw Error('身体不舒服，目前走不动');
    if(s.garden.care.task)throw Error('手里还有菜园安排，可先决定是否停下。');
    const view=homeView(h,now).her;
    bindGaze(s,view,now);
    if(arg.target==='resume'&&s.walkChoice?.spot){
      const [room,spot]=s.walkChoice.spot;
      s.walkChoice=null;
      return act(s,ctx,op,{action:'command',room,spot},actor,now);
    }
    const pos=arg.pos??walkingPoint(view,s,now,arg.target);
    if(!Array.isArray(pos)||pos.length!==2||!pos.every(Number.isFinite))throw Error('请给出落脚点的 x,z');
    const room=roomAtPoint(pos);
    if(!room||!freeGround(pos)){
      const q=normalizeFreePoint(pos);
      throw Error('这里没有可通行的落脚点，原路线不变。'+(q?'附近可以考虑 '+q.map(n=>n.toFixed(3)).join(','):'可查地图或换个方向。'));
    }
    if(s.work?.goal?.every((v,i)=>v===pos[i]))return {message:'这一项已在进行'};
    const name=room.name+'（'+pos.map(n=>+n.toFixed(2)).join(',')+'）';
    const target={room:room.id,spot:'free',pos:pos.slice(),label:name,kind:'free',pose:'stand',
      walkText:'正往'+name+'走',actText:'走到了'+name,dwellMs:0,elev:0,facing:currentFacing(h,now)};
    if(arg.target==='resume')s.walkChoice=null;
    interrupt(s,ctx,now,'自己改了路线');
    h.dwell=null;h.command=null;h.freeTarget=null;h.reactionUntil=0;
    if(!beginRoute(h,target,now))throw Error('这里暂时没有连通的路，原路线不变。');
    const path=h.route.points,b=path.at(-2);
    if(Math.hypot(b[0]-pos[0],b[1]-pos[1])>1e-4)
      target.facing=Math.atan2(pos[0]-b[0],b[1]-pos[1])*180/Math.PI;
    s.work={label:'wander',phase:'arriving',steps:['wander'],dest:[room.id,'free'],goal:pos.slice(),
      name,source:ctx.source,scope:ctx.scope,number:routeNumber(ctx),due:h.route.arriveAt};
    if(s.walkChoice?.name===name)s.walkChoice=null;
    log(ctx,now,PET,'出发去'+name,'出发');
    return {message:'已出发去'+name+'，还在路上，可转头、停下或改道。'};
  }
  let use=a==='toilet'?'toilet':null;
  if(a==='use'){
    if(typeof arg.target!=='string'||!Object.hasOwn(FURNITURE_USES,arg.target)){
      const special={'her_room/bed':'sleep','kitchen/stove':'make_tea 或 make_cocoa','kitchen/snack':'snack_eat','deli/counter':'buy_meal（去熟食店点餐）','bakery/counter':'buy_dessert（需用菜园金币购买甜品）','her_room/wardrobe':'change_outfit','balcony/chair':'window'};
      if(Object.hasOwn(special,arg.target))throw Error('这个位置有单独动作 '+special[arg.target]);
      if(arg.target==='living/tv')throw Error('电视需要先由主人投屏，走到电视旁不会开始播放。');
      if(String(arg.target).startsWith('garden/'))throw Error('菜园照料用 garden_care，已有安排按编号选 garden_resume。');
      throw Error('这里没有通用使用动作。可查看 room_status 里的家具用法，走过去用 go。');
    }
    use=arg.target;
    if(use==='her_room/bedside'){
      if(!s.home.bedsideWater)throw Error('床头的水已喝完。还有厨房水槽、客厅饮水机和热饮可选。');
      if(s.home.room==='her_room' && s.home.spot==='bed' && !s.home.walking && !s.home.route)use='bed_sip';
    }
  }
  const trip=use?directedTrip(use,now):null;
  if(use&&!trip)throw Error('这里暂时无法使用。');
  if(trip||a==='command'||Object.hasOwn(plans,a)){
    if(s.home.asleep||s.home.sleepPending)throw Error(PET+'在休息，请先叫醒她');
    if(s.garden.care.task)throw Error(PET+'正在照料菜园');
    if((a==='brew'||a==='brew_cocoa')&&(s.kettle!=='boiled'||s.cup))throw Error('要先烧开水并腾出空杯');
    if((a==='make_tea'||a==='make_cocoa')&&s.cup)throw Error(isPetCup(s.cup)?PET+'手里已经捧着'+warmthDrink(s.cup,now)+'了':'杯子在主人手里，先腾出空杯');
    if(['sip','serve_owner'].includes(a)&&!isPetCup(s.cup))throw Error(PET+'手里没有热饮');
    if(a==='eat_snack'&&!s.snack)throw Error(PET+'手里没有正在吃的零食');
    let chosenSnack='', chosenSnackLabel='';
    if(a==='take_snack'||a==='snack_eat'){
      const [k,item]=snackOf(arg.snack||arg.target);
      if(s.snack)throw Error('她正在吃手里的'+(foodSpec(s.snack.kind)?.label||'点心')+'，等吃完再去拿别的');
      if((s.pantry[k]||0)<=0)throw Error('零食柜里的'+item.label+'吃完了，请先补货');
      chosenSnack=k;chosenSnackLabel=item.label;
    }
    let chosenDessert='', chosenDessertLabel='';
    const meal=a==='buy_meal'||a==='owner_buy_meal';
    if(a==='buy_dessert'||a==='shop_buy'||meal){
      const [id,item]=shopItemOf(foodArg);
      if(meal!==isMeal(id))throw Error('请从对应店铺的菜单选菜。');
      if(meal&&s.snack)throw Error('手里还有吃的，吃完再去点餐吧。');
      if(meal&&s.work?.steps?.some(k=>k==='serve_meal')&&s.work.dessert===id&&s.work.label!==a)
        throw Error('这道菜正在点单，先停下原安排再切换付款方式。');
      const price=shopPrice(s,item);
      const coins=Number(s.garden?.coins)||0;
      if(a!=='owner_buy_meal'&&coins<price)throw Error(`菜园金币不足：购买${item.label}需要 ${price} 金币，当前只有 ${coins} 金币（差 ${price-coins} 金币），可以先去菜园收获并卖出作物赚金币。`);
      chosenDessert=id;chosenDessertLabel=`${item.label}（${price}金币）`;
    }
    let chosenOutfit='', chosenOutfitLabel='';
    if(a==='change_outfit'){
      const [k,item]=outfitOf(arg.outfit||arg.target);
      if(s.outfit===k)return {message:'她身上现在正穿着'+item.label};
      chosenOutfit=k;chosenOutfitLabel=item.label;
    }
    let chosenTreeMode='';
    if(a==='tree_light'){
      const mode=treeModeOf(arg.mode ?? arg.target ?? (typeof arg.on==='boolean' ? (arg.on?'twinkle':'off') : ''), s.christmasTree);
      if(s.christmasTree===mode)return {message:'客厅的迷你圣诞树现在已经是'+TREE_MODES[mode]+'了'};
      chosenTreeMode=mode;
    }
    let chosenGlobe=null;
    if(a==='snow_globe'){
      const intent=snowGlobeIntent(arg, s.snowGlobe.melody);
      if(intent.cmd==='stop' && !s.snowGlobe.playing)return {message:'书桌上的鲸鱼雪花水晶球八音盒本来就安静停着'};
      chosenGlobe=intent;
    }
    const dest=trip?[trip.room,trip.spot]:[arg.room,arg.spot];
    if(a==='command'&&!Object.hasOwn(HOME_LAYOUT.spots[dest[0]]||{},dest[1]))throw Error('未知的家具位置');
    if((trip ? !!s.work?.use : s.work?.label===a) && (!(trip||a==='command')||s.work.dest.join('/')===dest.join('/')) && (!chosenSnack||s.work.snack===chosenSnack) && (!chosenDessert||s.work.dessert===chosenDessert) && (!chosenOutfit||s.work.outfit===chosenOutfit) && (!chosenTreeMode||s.work.treeMode===chosenTreeMode) && (!chosenGlobe||(s.work.globe?.cmd===chosenGlobe.cmd && s.work.globe?.melody===chosenGlobe.melody)))return {message:'这一项已在进行'};
    if((a==='tea_window'||a==='cocoa_window') && s.cup?.holder==='主人')throw Error('杯子在主人手里，等递杯后再去');
    if(a==='tea_window' && isPetCup(s.cup) && drinkKey(s.cup)!=='tea')throw Error('杯里装的是热可可，先喝完再泡茶');
    if(a==='cocoa_window' && isPetCup(s.cup) && drinkKey(s.cup)!=='cocoa')throw Error('杯里装的是茶，先喝完再冲热可可');
    interrupt(s,ctx,now,'改做另一件事');
    const steps=trip?['use_spot']:a==='command'?['move']:[...plans[a]];
    if((a==='tea_window'||a==='cocoa_window') && isPetCup(s.cup)){delete s.cup.drinkUntil; steps.splice(0,steps.length,'window','sip');}
    if((a==='make_tea'||a==='make_cocoa'||a==='tea_window'||a==='cocoa_window') && s.kettle==='boiled' && steps[0]==='boil') steps.shift();
    s.work={label:a,use,steps,dest,snack:chosenSnack,dessert:chosenDessert,outfit:chosenOutfit,treeMode:chosenTreeMode,globe:chosenGlobe,source:ctx.source,scope:ctx.scope};
    if(a==='command')s.work.number=routeNumber(ctx);
    if(meal)s.work.quote=shopPrice(s,shopMap()[chosenDessert]);
    const planLabel=trip?(a==='use'?FURNITURE_USES[arg.target]:'去洗手间'):{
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
      eat_snack:'把手里剩下的'+(s.snack?(foodSpec(s.snack.kind)?.label||'零食'):'零食')+'吃完',
      snack_eat:'去零食柜拿'+chosenSnackLabel+'吃',
      buy_dessert:'去海风甜品店买'+chosenDessertLabel,
      buy_meal:'去暖潮熟食店吃'+chosenDessertLabel,
      owner_buy_meal:'请'+PET+'去暖潮熟食店吃'+(shopMap()[chosenDessert]?.label||'熟食')+'（不扣菜园金币）',
      shop_buy:'去海风甜品店买'+chosenDessertLabel,
      change_outfit:'去卧室衣柜换上'+chosenOutfitLabel,
      tree_light:'去客厅迷你圣诞树旁把灯调成'+(TREE_MODES[chosenTreeMode]||'星光闪烁'),
      snow_globe:chosenGlobe?.cmd==='stop'?'去书桌前停下鲸鱼雪花水晶球八音盒':(chosenGlobe?.cmd==='shake'?'去书桌前摇一摇鲸鱼雪花水晶球':'去书桌前给鲸鱼雪花水晶球上发条放《'+(SNOW_GLOBE_MELODIES[chosenGlobe?.melody]||'平安夜')+'》')
    }[a];
    log(ctx,now,actor,'发起'+planLabel,'安排');
    if(nextStep(s,ctx,now)===false)throw Error("暂时找不到到达这里的路线");
    tick(s,ctx,now);return {message:s.work?'已经开始，'+s.home.activity:'动作已完成'};
  }
  if(!HOME_ACTIONS.includes(a))throw Error('没有这项家具操作');
  if(['place','go','sleep','wake'].includes(a))interrupt(s,ctx,now,'换了行动');
  if(a==='place')s.hold=null;
  const safe={at:now,action:a,selfDirected:isPetActor(actor),text:arg.text,pos:arg.pos,free:arg.free===true,on:arg.on};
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
  globalThis.__LIVING_PET_BOT_NAME__ = PET;
  const now=q.now??Date.now(),s=q.state||initial(now,q.legacy),ctx={events:[],finished:[],source:q.source,scope:q.scope};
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
    const before=structuredClone(s),n=ctx.events.length,m=ctx.finished.length;
    try{result=act(s,ctx,q.op,q.args,q.actor,now);tick(s,ctx,now);}
    catch(e){for(const k of Object.keys(s))if(!Object.hasOwn(before,k))delete s[k];Object.assign(s,before);ctx.events.length=n;ctx.finished.length=m;result={error:e.message};}
  }
  const v=homeView(s.home,now);v.room=roomView(s.social,now);
  bindGaze(s,v.her,now);
  // A map hint is computed, never placed in the persistent home state.
  try{v.navigation=navigation(s,v.her,now);}catch{v.navigation={};}
  const garden=gardenView(s.garden,now);garden.care.character=v.her;
  garden.care.queued=garden.care.queue.length;
  if(!garden.care.task && garden.care.queued)garden.care.status=gardenWait(s,now);
  const dk=s.cup?drinkKey(s.cup):'';
  const heldItem=s.snack?foodSpec(s.snack.kind):null;
  const shopCatalog=loadShopCatalog();
  const sg=s.snowGlobe;
  const sgPlaying=Boolean(sg.playing && (!sg.playUntil || now<sg.playUntil));
  const menu=it=>({id:it.id,label:it.label,short:it.short,feel:it.feel||'',unit:it.unit,
    price:shopPrice(s,it),defaultPrice:it.price,hunger:it.hunger,desc:it.desc||'',owned:s.desserts[it.id]||0});
  const menuById=new Map(shopCatalog.items.map(it=>[it.id,it]));
  const counter=items=>({coins:Number(s.garden?.coins)||0,items:items.map(menu),
    bag:Object.fromEntries(items.map(it=>[it.id,s.desserts[it.id]||0]))});
  v.life={
    gardenWait:gardenWait(s,now,false)?gardenWait(s,now):"",
    gardenOptions:s.garden.care.queue.map(j=>queueEntry(s.garden,j,now)),
    uses:FURNITURE_USES,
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
    snackSource:s.snack?.source||(s.snack?(Object.hasOwn(SNACKS,s.snack.kind)?'pantry':'shop'):''),
    snackLabel:heldItem?heldItem.label:'',
    snackFeel:heldItem?(heldItem.feel||''):'',
    snackDesc:heldItem?snackFull(heldItem):'',
    eating:Boolean(s.snack && !s.snack.paused),
    pantry:{...s.pantry},
    pantryMax:PANTRY_MAX,
    pantryLimits:pantryLimits(),
    pantryCapacity:Object.keys(SNACKS).reduce((sum,k)=>sum+snackMax(k),0),
    shop:{name:shopCatalog.name,...counter(shopCatalog.items.filter(it=>!isMeal(it.id)))},
    deli:{name:deliName,...counter(mealIds.map(k=>menuById.get(k)).filter(Boolean)),
      order:s.work?.steps?.includes('serve_meal')?s.work.dessert:'',
      progress:!s.work?.steps?.includes('serve_meal')?'':s.work.phase==='eating'?'正在窗边吃':
        s.work.steps[0]==='serve_meal'?'已点好，正去窗边等':'已安排去吃'},
    outfit:s.outfit,
    outfitLabel:OUTFITS[s.outfit]?.label||'蓝白女仆裙',
    outfits:Object.entries(OUTFITS).map(([id,o])=>({id,label:o.label,short:o.short,desc:o.desc})),
    whaleLamp:s.whaleLamp,
    christmasTree:s.christmasTree,
    christmasTreeLabel:TREE_MODES[s.christmasTree]||'星光闪烁',
    snowGlobe:{
      playing:sgPlaying,
      melody:sg.melody,
      melodyLabel:SNOW_GLOBE_MELODIES[sg.melody]||'平安夜',
      snowing:now<(sg.snowUntil||0),
      snowUntil:sg.snowUntil||0,
      woundAt:sg.woundAt||0,
      playUntil:sgPlaying?(sg.playUntil||0):0
    },
    work:s.work?.label==='use'?('use '+(s.work.use==='bed_sip'?'her_room/bedside':s.work.use)):(s.work?.label||''),
    workPhase:s.work?.phase||'',workLeftMs:s.work?Math.max(0,s.work.due-now):0,
    external:media[s.external]||'',
    clip:s.clip,
    held:!!s.hold
  };
  return {state:s,home:v,garden,events:ctx.events,finished:ctx.finished,result};
}
if(process.argv[1]?.endsWith('house.mjs')){
  for await(const line of createInterface({input:process.stdin,crlfDelay:Infinity})){
    try{console.log(JSON.stringify(handle(JSON.parse(line))));}
    catch(e){console.log(JSON.stringify({fault:e.message}));}
  }
}

import {isMeal,specials,mealIds} from './deli-menu.js';
import * as T from './vendor/three.module.js';
import {craft} from './coastal-craft.js';

const milk=0xfff1cd, white=0xfffcf4, honey=0xe89e3b, toast=0xac4e1c, cocoa=0x592a27;
const teal=0x207072, rose=0xe7435a, mint=0x63903f, apricot=0xffac61, jam=0x6a479a, berry=0x33375e;
const tau=Math.PI*2, flat=[Math.PI/2,0,0];
const stock=new Map();
// These hand-sized models are also used for the confectionery case and menu portraits.
export function serving(kind,scale=1) {
  if(!stock.has(kind)) {
    const tray=new T.Group(), c=craft(tray,kind,{roughness:.58});
    const {oval,box,cyl,ring,rod,panel}=c;
    function plate(r=.08){
      cyl(white,0,.007,0,r,r*.73,.012,null,30);
      ring(teal,0,.013,0,r*.92,.0016,flat);
    }
    function cream(x,y,z,r){
      for(let i=0;i<6;i++)oval(white,x+Math.cos(i*tau/6)*r*.48,y,z+Math.sin(i*tau/6)*r*.48,r*.54,r*.68,r*.54);
      oval(white,x,y+r*.48,z,r*.65,r*.66,r*.65);
    }
    function strawberry(x,y,z,r) {
      oval(rose,x,y,z,r,r*1.25,r);
      for(let j=0;j<4;j++)oval(mint,x+Math.sin(j*1.57)*r*.57,y+r,z+Math.cos(j*1.57)*r*.57,r*.58,r*.18,r*.58);
      for(let j=0;j<6;j++)oval(milk,x+Math.sin(j*1.047)*r,y,z+Math.cos(j*1.047)*r,r*.068,r*.1,r*.068);
    }
    switch(kind){
      case 'strawberry_cake':
        plate();
        for(const [y,h,col] of [[.025,.024,honey],[.04,.011,white],[.049,.008,rose],[.062,.019,honey],[.078,.015,white],[.088,.005,0xff99a2]])cyl(col,0,y,0,.061,.061,h,null,28);
        for(let j=0;j<6;j++)cream(Math.cos(j*tau/6)*.044,.095,Math.sin(j*tau/6)*.044,.012);
        strawberry(0,.109,0,.018);break;
      case 'egg_tart':
        plate(.068);
        cyl(toast,0,.031,0,.057,.039,.036);
        for(let j=0;j<22;j++)oval(honey,.051*Math.sin(j*tau/22),.048,.051*Math.cos(j*tau/22),.009,.01,.009);
        oval(0xffc02f,0,.05,0,.048,.009,.048);
        for(let j=0;j<6;j++)oval(0xaf4e18,.027*Math.cos(j*2),.057,.022*Math.sin(j*2),.005+j*.0006,.0017,.004);
        break;
      case 'dumplings':
        plate(.082);
        for(const [x,z] of [[-.033,-.024],[.025,-.028],[-.022,.024]]){
          oval(milk,x,.028,z,.027,.016,.018);
          for(let j=-3;j<=3;j++)oval(white,x+j*.007,.042-j*j*.0014,z+j*j*.00085,.005,.007,.005,[0,0,-.16*j]);
        }
        cyl(white,.033,.019,.026,.021,.017,.012);cyl(cocoa,.033,.026,.026,.017,.017,.002);break;
      case 'whale_cookie': {
        plate(.082);
        const tail=new T.Shape();
        tail.moveTo(0,.015);tail.bezierCurveTo(-.022,.046,-.06,.037,-.066,.047);
        tail.bezierCurveTo(-.067,.005,-.031,-.007,-.018,-.012);tail.lineTo(-.013,-.046);
        tail.lineTo(.013,-.046);tail.lineTo(.018,-.012);tail.bezierCurveTo(.031,-.007,.067,.005,.066,.047);
        tail.bezierCurveTo(.06,.037,.022,.046,0,.015);tail.closePath();
        c.form(new T.ExtrudeGeometry(tail,{depth:.012,bevelThickness:.002,bevelSize:.002,bevelSegments:2,curveSegments:8}),honey,0,.016,.006,1,1,1,[-Math.PI/2,0,0]);
        for(const s of [-1,1]){
          oval(cocoa,.051*s,.026,-.019,.014,.007,.014);
          for(let j=0;j<3;j++)oval(white,s*(.017+.012*j),.031,.003-j*.005,.003,.002,.003);
        }break;}
      case 'salt_bagel':
        ring(toast,0,.029,0,.047,.027,flat);ring(0xd78937,0,.038,0,.047,.026,flat);
        for(let i=0;i<36;i++){
          const t=i*2.4,r=.046+Math.sin(7*i)*.014;
          oval(i%4?milk:cocoa,r*Math.sin(t),.064-(i%4)*.0007,r*Math.cos(t),.002,.0016,.004,[0,i,0]);
        }break;
      case 'croissant':
        for(let j=-4;j<=4;j++){
          const k=Math.abs(j),size=.033-.0048*k;
          oval(j%2?0xd07321:honey,j*.017,.011+size,k*k*.003-.018,.021-k*.002,size,size*1.34,[0,-j*.25,0]);
          if(k<4)oval(0xffca6c,j*.017,.012+size*1.93,k*k*.003-.018,.0038,.003,size*.52,[0,-j*.25,0]);
        }break;
      case 'matcha_mochi':
        plate(.082);
        for(const [x,z] of [[0,-.032],[-.034,.025],[.034,.025]]){
          oval(0xa2bf60,x,.038,z,.034,.027,.034);
          for(let n=0;n<8;n++)oval(n%2?0x688a35:milk,x+.018*Math.cos(n*2.4),.063-(n%3)*.001,z+.015*Math.sin(n*2.4),.002,.0015,.002);
        }break;
      case 'blueberry_donut':
        ring(0xc17534,0,.028,0,.046,.027,flat);ring(0xb483da,0,.044,0,.046,.024,flat);
        for(let j=0;j<26;j++){
          const a=j*2.4,r=.047+Math.sin(j*4)*.009;
          box([white,rose,honey][j%3],r*Math.cos(a),.067,r*Math.sin(a),.009,.003,.003,[0,j,0]);
        }
        for(const a of [3.25,3.8,4.35])oval(berry,.045*Math.cos(a),.077,.045*Math.sin(a),.012,.012,.012);
        break;
      case 'mango_ice':
        cyl(teal,0,.036,0,.057,.036,.07);ring(milk,0,.071,0,.057,.003,flat);
        ring(0xffc259,0,.043,0,.048,.002,flat);
        oval(0xff9e17,-.022,.083,0,.037,.035,.038);
        oval(0xffce53,.022,.095,0,.033,.033,.033);
        box(0xd38a36,-.028,.128,-.022,.026,.062,.008,[0,0,.38]);
        cream(.005,.127,0,.018);
        oval(mint,.019,.146,.004,.018,.004,.008,[0,0,.4]);break;
      case 'peach_yogurt':
        for(const [i,col] of [0xc87743,white,0xff9578,white,honey,white].entries())
          cyl(col,0,.011+i*.018,0,.036+(i+1)*.003,.036+i*.003,.018);
        ring(0xe6ffff,0,.11,0,.054,.003,flat);
        for(let j=0;j<10;j++)box(j%3?0xff8a71:apricot,.032*Math.cos(j*2.4),.12,.032*Math.sin(j*2.4),.017,.017,.017,[.1,j,.2]);
        cream(0,.128,0,.018);oval(mint,.008,.147,0,.015,.004,.01,[.1,0,.54]);break;
      case 'shrimp_rice': {
        const s=new T.Shape();s.moveTo(-.048,0);s.quadraticCurveTo(-.077,0,-.061,.032);
        s.lineTo(-.016,.105);s.quadraticCurveTo(0,.125,.016,.105);
        s.lineTo(.061,.032);s.quadraticCurveTo(.077,0,.048,0);s.closePath();
        c.form(new T.ExtrudeGeometry(s,{depth:.045,bevelThickness:.005,bevelSize:.005,bevelSegments:3}),white,0,.006,-.0225);
        box(0x1d4038,0,.029,0,.056,.058,.058);
        for(let i=0;i<5;i++)oval(i%2?0xffc09a:0xfe8161,.016*Math.sin(i*.75),.078+.012*Math.cos(i*.75),.03,.009,.008,.005);
        break;}
      case 'cheese_sandwich':
        for(const [j,col] of [toast,milk,mint,rose,0xffb615,milk,toast].entries()){
          const r=(j===2||j===4)?.096:.091;
          cyl(col,0,.009+j*.011,0,r,r,.012,[0,.12*j/6,0],3);
        }
        for(let i=-2;i<=2;i++)oval(0x86b356,i*.028,.033,-.043,.019,.009,.012);
        break;
      case 'duck_rice':
      case 'char_siu':
      case 'braised_tofu':
      case 'scallion_chicken': {
        const duck=kind==='duck_rice', tofu=kind==='braised_tofu', chicken=kind==='scallion_chicken';
        const y=duck?.063:.018;
        if(duck){
          cyl(teal,0,.006,0,.046,.044,.012);
          cyl(white,0,.031,0,.083,.046,.046,null,32);
          ring(teal,0,.052,0,.082,.003,flat);
          oval(milk,0,.052,0,.078,.019,.075);
          for(let i=0;i<46;i++)oval(white,Math.sin(i*2.4)*.063,.061,Math.cos(i*2.4)*.063,.004,.003,.005);
        }else plate(.09);
        for(let j=0;j<4;j++){
          const a=j*.64;
          oval(j%2?0x89b636:0x4f8e3e,-.045+.019*Math.cos(a),y+.008,.012-.044*Math.sin(a),.019,.008,.032,[.22,a,.08]);
        }
        if(chicken){
          for(let j=0;j<2;j++){
            const z=.026-j*.054;
            rod(milk,[.02,y+.022,z],[.069,y+.04,z],.007);
            for(const s of [-1,1])oval(white,.069,y+.042,z+s*.006,.009,.008,.007);
            oval(0xb74918,-.007,y+.024,z,.044,.024,.027,[0,0,.21]);
            oval(0xf6a040,-.011,y+.04,z,.032,.012,.022,[0,0,.14]);
          }
        }else if(tofu){
          for(let j=0;j<8;j++){
            const x=(j%3-1)*.036,z=(Math.floor(j/3)-1)*.036;
            box(0x98461c,x,y+.014,z,.034,.026,.034,[0,j*.04,.07]);
            box(0xe89b40,x,y+.027,z,.032,.003,.032,[0,j*.04,.07]);
          }
          for(let j=0;j<2;j++)box(0xba6423,j*.031-.023,y+.038,0,.032,.019,.033,[.08,.26,.06]);
        }else{
          for(let i=0;i<5;i++){
            const x=i*.018-.028, z=.022-.006*i;
            oval(duck?0xa14a21:0xb33524,x,y+.018,z,.016,.013,.046,[0,-.28,.44]);
            oval(duck?0xf4ba77:0xf28f79,x-.003,y+.025,z,.012,.009,.038,[0,-.28,.44]);
            oval(duck?0xce5917:0x8f2113,x+.004,y+.033,z,.008,.005,.043,[0,-.28,.44]);
          }
          if(duck){
            oval(white,-.035,y+.021,-.035,.027,.012,.03);
            oval(0xffaa00,-.035,y+.032,-.035,.017,.007,.018);
          }else for(let i=0;i<4;i++){
            cyl(0x5f9e35,-.056+i*.006,.03+i*.003,.022-i*.015,.018,.018,.007,[.19,0,-.27]);
            cyl(0xc7de70,-.056+i*.006,.034+i*.003,.022-i*.015,.015,.015,.003,[.19,0,-.27]);
          }
        }
        for(let j=0;j<14;j++){
          const a=j*2.4,x=.033*Math.sin(a),z=.026*Math.cos(a);
          oval(j%3?0x6ea22d:milk,x,y+(chicken?.053:tofu?.047:.037),z,.005,.002,.0025,[0,j,0]);
        }
        break;
      }
      case 'chongqing_noodles':
        cyl(white,0,.006,0,.042,.045,.012,null,28);
        cyl(white,0,.036,0,.078,.042,.052,null,30);
        ring(white,0,.064,0,.076,.0042,flat);
        ring(teal,0,.0675,0,.078,.0024,flat);
        ring(0xc8432b,0,.054,0,.072,.0018,flat);
        cyl(0xb82812,0,.0635,0,.071,.071,.003,null,28);
        cyl(0xdc4418,0,.0652,0,.061,.061,.0014,null,24);
        for(let j=0;j<5;j++){
          const a=j*tau/5;
          ring(j%2?0xf2cc68:0xe6b84c,Math.cos(a)*.016,.068+j*.0018,Math.sin(a)*.016,.024-(j%2)*.003,.0052,[Math.PI/2+.14*Math.sin(a),0,.14*Math.cos(a)]);
        }
        for(const [x,y,z,sx,sy,sz,ry] of [
          [-.016,.077,.014,.024,.016,.020,.35],
          [.014,.078,.018,.023,.015,.019,-.3],
          [-.002,.081,-.003,.025,.017,.021,.8],
          [.025,.076,-.004,.021,.015,.018,1.1],
          [-.027,.075,-.007,.020,.015,.018,-.65]
        ]) box(ry>0?0x662d18:0x7b3920,x,y,z,sx,sy,sz,[.1,ry,.08]);
        for(const [x,z,ry] of [[-.035,-.026,.4],[-.014,-.040,-.1],[.010,-.042,-.5]]){
          oval(0x4a8235,x,.072,z,.016,.005,.022,[-.22,ry,.1]);
          oval(0xdbe8c5,x*.78,.069,z*.78,.005,.004,.011,[0,ry,0]);
        }
        for(let j=0;j<10;j++){
          const a=j*2.35,r=.015+(j%3)*.016;
          oval(j%3===0?0xe8c47a:0x6ec24b,Math.cos(a)*r,.086-(j%2)*.004,Math.sin(a)*r,.0045,.003,.0045);
        }
        for(let i=0;i<12;i++){
          const a=i*tau/12+.18;
          oval(i%3?0xe95115:0xff9c2b,.056*Math.sin(a),.066,.056*Math.cos(a),.003+i%3*.001,.0014,.0024);
        }
        for(let i=0;i<6;i++){
          const a=i*.59;
          ring(0x3d8938,.026*Math.sin(a),.09,.012*Math.cos(a),.0037,.0011,[Math.PI/2+.28,0,a]);
        }
        break;
      default:throw Error('Unknown bakery item');
    }
    c.bake();stock.set(kind,tray);
  }
  const item=stock.get(kind).clone();item.scale.setScalar(scale);return item;
}

export const atlasItems=Object.freeze([
  {"id": "strawberry_cake", "label": "草莓味蛋糕", "price": 20, "short": "草莓蛋糕", "desc": "松软海绵胚配鲜奶油与新鲜草莓，现切装盒"},
  {"id": "egg_tart", "label": "蛋挞", "price": 10, "short": "蛋挞", "desc": "金黄酥脆千层挞皮配焦糖奶香嫩滑蛋液"},
  {"id": "dumplings", "label": "饺子", "price": 10, "short": "饺子", "desc": "现包现煮，薄皮小饺子盛在白瓷盘里，配一碟香醋"},
  {"id": "whale_cookie", "label": "鲸尾曲奇", "price": 6, "short": "鲸尾曲奇", "desc": "鲸尾形黄油曲奇，尾尖蘸了一点黑巧克力。"},
  {"id": "salt_bagel", "label": "海盐贝果", "price": 8, "short": "海盐贝果", "desc": "麦香小贝果，烤脆的面皮上撒了海盐和芝麻。"},
  {"id": "croissant", "label": "蜂蜜可颂", "price": 9, "short": "蜂蜜可颂", "desc": "刷过薄薄一层蜂蜜，掰开能看见黄油酥皮。"},
  {"id": "matcha_mochi", "label": "抹茶大福", "price": 11, "short": "抹茶大福", "desc": "糯米皮裹住抹茶奶油与红豆沙，薄薄一层茶粉。"},
  {"id": "blueberry_donut", "label": "蓝莓甜甜圈", "price": 12, "short": "蓝莓甜甜圈", "desc": "蓝莓果酱淋面，点了几颗鲜蓝莓和糖针。"},
  {"id": "mango_ice", "label": "芒果冰淇淋", "price": 14, "short": "芒果冰淇淋", "desc": "双球芒果冰淇淋配香草奶霜和一片威化。"},
  {"id": "peach_yogurt", "label": "蜜桃酸奶杯", "price": 15, "short": "蜜桃酸奶杯", "desc": "蜜桃丁、酸奶和脆燕麦层层叠在小杯里。"},
  {"id": "shrimp_rice", "label": "鲜虾饭团", "price": 12, "short": "鲜虾饭团", "desc": "捏成三角的米饭，包着鲜虾，外面裹一片海苔。"},
  {"id": "cheese_sandwich", "label": "芝士三明治", "price": 16, "short": "芝士三明治", "desc": "烤吐司夹着融化的芝士、番茄和脆生菜。"},
  {"id": "chongqing_noodles", "label": "重庆小面（牛肉）", "price": 25, "short": "重庆牛肉小面", "desc": "劲道碱水面浸在红亮麻辣汤底里，铺满软烂卤牛肉块，配青菜、花生碎和葱花。"}
]);

export const boardDefaults=atlasItems.filter(it=>!isMeal(it.id));
export const mealDefaults=mealIds.map(id=>[...atlasItems,...specials].find(it=>it.id===id));

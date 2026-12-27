// Shared by the worker, menu board and food portraits. Keep the original purchase IDs.
export const deliName='暖潮熟食店';
export const specials=Object.freeze([
  {id:'duck_rice',label:'脆皮烧鸭饭',unit:'一碗',price:22,hunger:.39,feel:'皮脆肉嫩的',eatMs:12000,desc:'刚出炉的烧鸭切片，配上青菜、半颗溏心蛋和淋汁米饭。',aliases:['烧鸭饭','烧鸭']},
  {id:'char_siu',label:'蜜汁叉烧',unit:'一盘',price:18,hunger:.28,feel:'焦香的',eatMs:10000,desc:'炉边烤出琥珀色的蜜边，切厚片，配爽脆的黄瓜。',aliases:['叉烧','蜜汁叉烧肉']},
  {id:'scallion_chicken',label:'葱油鸡腿',unit:'一份',price:16,hunger:.27,feel:'葱香浓郁的',eatMs:9500,desc:'嫩鸡腿浇上热葱油，撒几粒白芝麻，搭一小撮鲜葱。',aliases:['鸡腿','葱油鸡']},
  {id:'braised_tofu',label:'五香卤豆干',unit:'一碟',price:8,hunger:.16,feel:'卤香的',eatMs:7500,desc:'慢火卤透的豆干，切成小方块，拌上芝麻与香葱。',aliases:['豆干','卤豆干','卤香干']}
]);
export const mealIds=Object.freeze(['dumplings','chongqing_noodles',...specials.map(it=>it.id),'shrimp_rice','cheese_sandwich']);
export const isMeal=id=>mealIds.includes(id);


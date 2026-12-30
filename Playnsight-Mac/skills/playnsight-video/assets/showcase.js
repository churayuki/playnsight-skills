function storeBlock(){
 return `<div class="stack"><h3><span>Playnsightを</span><span>ダウンロード</span></h3><div class="stores">${[['ios','App Store','iPhone・iPad'],['android','Google Play','Android']].map(([key,label,os])=>`<div class="store"><img src="${media[key]}" alt="${label}のダウンロード用QR"><div><small>${os}</small><b>${label}</b></div></div>`).join('')}</div></div>`
}
const previews={
 swing:['試合の流れ','試合の流れはどこで変わった？','得失点の推移から、連続失点や反撃のきっかけを振り返れます。','試合レポートの累積得失点グラフ'],
 clutch:['勝負どころ','大事な一本を取り切れた？','ノーアドの決定点で、どちらが何本取ったかを比べられます。','試合レポートのディサイディングポイント別の得点率'],
 board:['成績の推移','サーブの得点率は伸びている？','試合を重ねると、サーブの得点率や1stイン率の変化を追えます。','ダッシュボードの主要スタッツの推移']
};
let featured='swing';
function featureOptions(){
 return Object.entries(previews).map(([key,item])=>`<button data-feature="${key}" aria-pressed="${key===featured}">${item[0]}</button>`).join('')
}
function featureSample(){
 const [label,title,desc,alt]=previews[featured];
 return `<div class="stack"><h3>${title}</h3><p>${desc}</p></div>
 <button class="chartCrop ${featured}" data-flow="sample" aria-label="${label}のアプリ画面を拡大"><img alt="${alt}の例" src="${media[featured]}"></button>`
}
function chooseFeature(key){
 if(!Object.hasOwn(previews,key))return;
 featured=key;
 document.querySelectorAll('[data-feature]').forEach(el=>el.setAttribute('aria-pressed',el.dataset.feature===key));
 if($('example'))$('example').innerHTML=featureSample();
 if($('fullScreen')){$('fullScreen').src=media[key];$('fullScreen').alt=previews[key][3]+'の例'}
}
function wordmark(){
 return `<div class="appBrand"><img alt="Playnsight" src="${media.logo}"></div>`
}
function importPanel(){
 return `
 <div class="brandTitle">${wordmark()}<h2><span>この試合のスタッツを</span><span>アプリで見る</span></h2></div>
 <div class="showcase">
  <div class="picks" role="group" aria-label="分析例を選択">${featureOptions()}</div>
  <div id="example" aria-live="polite">${featureSample()}</div>
  <div class="line split"><span>アプリの表示例</span><button class="zoom" data-flow="expand">画面全体を見る <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M14 4h6v6m0-6-8 8M10 20H4v-6m0 6 8-8"/></svg></button></div>
 </div>
 <div class="guide"><button class="main" data-flow="finish">確認して取り込みへ →</button>
 <small>修正内容をCodexに渡すと、確定後に登録用QRまたはファイルを受け取れます。</small></div>
 ${storeBlock()}`;
}

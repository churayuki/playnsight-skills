// Keep snapshot IDs separate from the numbers displayed after insertions and deletions.
function changeText(edits,{added,deleted}){
 return ['修正 '+edits+'点',added.length?'追加 '+added.length+'点':'',deleted.length?'削除 '+deleted.length+'点':''].filter(Boolean).join('　')
}
function updateOrderBar(){
 $('orderBar').hidden=!visible.includes(idx)&&!removed;
 text('targetPoint','#'+(idx+1)+(refs[idx]?' を選択中':' 追加した点'));
 $('insertPoint').disabled=!flexible||incomplete();
 $('removePoint').disabled=!flexible||incomplete()||P.length===1;
 $('restorePoint').hidden=!removed;
 $('restorePoint').disabled=incomplete();
 text('orderInfo',!flexible?'特別な進行記録があるため、抜けや重複はメモに残してください。':
  incomplete()?'空欄を入力してから操作できます。':removed?'削除して番号を振り直しました。':'')
}
function splicePoint(index,entry){
 stop();undo=null;
 const inserting=!!entry;
 function shift(set,marked){
  const next=new Set();
  for(const i of set){
   if(!inserting&&i===index)continue;
   next.add(i<index?i:i+(inserting?1:-1))
  }
  if(marked)next.add(index);
  return next
 }
 checked=shift(checked,entry?.checked);holds=shift(holds,entry?.held);
 if(inserting){
  P.splice(index,0,entry.point);refs.splice(index,0,entry.ref);removed=null
 }else{
  P.splice(index,1);refs.splice(index,1)
 }
 P.forEach((p,i)=>p.id=i+1);
 idx=Math.min(index,P.length-1);
 $('filter').value='all';tab('score');pick(idx);store()
}
$('removePoint').onclick=()=>{
 stop();const p=P[idx];
 text('removeDetail','#'+p.id+'　'+time(p.start)+' 〜 '+time(p.stop)+'　得点者 '+names[p.winner]+(p.memo?'　'+p.memo:''));
 $('removeDialog').showModal()
};
$('confirmRemove').onclick=()=>{
 if(P.length<2||!flexible||locked)return;
 $('removeDialog').close();
 removed={index:idx,point:P[idx],ref:refs[idx],checked:checked.has(idx),held:holds.has(idx)};
 splicePoint(idx,null);$('restorePoint').focus()
};
$('restorePoint').onclick=()=>{
 if(removed&&!locked){splicePoint(removed.index,removed);$('removePoint').focus()}
};
const gap=$('gapVideo'),form=$('insertForm'),timeKeys=['start','end','stop'];
let slot=0,lo=0,hi=0;
function place(at){
 slot=at;gap.pause();text('addError','');
 $('placeBefore').setAttribute('aria-pressed',at===idx);
 $('placeAfter').setAttribute('aria-pressed',at!==idx);
 lo=at?P[at-1].stop:0;hi=at<P.length?P[at].start:data.duration;
 const room=Math.floor(hi*1000)-Math.ceil(lo*1000)>=Math.ceil(1000/24);
 text('available',room?'追加できる範囲　'+lo.toFixed(3)+' 〜 '+hi.toFixed(3)+' 秒':
  'この位置には1コマ分の空きがありません。前後の点の「打球・区間」で開始か終了を調整してください。');
 $('confirmAdd').disabled=!room;
 for(const k of timeKeys){
  const el=$('add_'+k);
  el.value=!room?'':k==='start'?Math.ceil(lo*1000)/1000:k==='stop'?Math.floor(hi*1000)/1000:''
 }
 gap.currentTime=Math.max(0,lo);
 $('add_server').value=state[at]?.expectedServer??P[idx].server
}
gap.onloadedmetadata=()=>{gap.currentTime=Math.max(0,lo)};
for(const k of timeKeys){
 const box=document.createElement('div'),label=document.createElement('label'),el=document.createElement('input'),button=document.createElement('button');
 el.id='add_'+k;el.type='number';el.step='.001';el.required=true;el.placeholder='秒';
 label.textContent=schema[k]+'（秒）';label.append(el);
 button.type='button';button.textContent='ここ';button.setAttribute('aria-label','再生位置を'+schema[k]+'にする');
 button.onclick=()=>{gap.pause();el.value=gap.currentTime.toFixed(3);text('addError','')};
 box.append(label,button);$('newTimes').append(box)
}
for(const k of ['server','receiver','winner','service','result']){
 if(!schema[k])continue;
 const label=document.createElement('label'),select=document.createElement('select');
 label.textContent=schema[k];select.id='add_'+k;
 if(k!=='result'||data.rules.input_mode!=='simple'){
  select.add(new Option('選択してください',''));select.required=true
 }
 for(const [id,name] of Object.entries(options[k]))select.add(new Option(name,id));
 label.append(select);$('newScore').append(label)
}
$('add_result').onchange=()=>{
 if($('add_result').value==='d')$('add_service').value='2'
};
$('placeBefore').onclick=()=>place(idx);
$('placeAfter').onclick=()=>place(idx+1);
$('insertPoint').onclick=()=>{
 stop();form.reset();gap.preload='auto';
 text('placeBefore','#'+(idx+1)+' の前');text('placeAfter','#'+(idx+1)+' の後');
 $('addDialog').showModal();
 const after=idx+1<P.length?P[idx+1].start:data.duration;
 place(after>P[idx].stop&&!(V.currentTime<P[idx].start)?idx+1:idx)
};
$('addDialog').onclose=()=>gap.pause();
form.onsubmit=e=>{
 e.preventDefault();
 if(!flexible||locked)return;
 const p=Object.fromEntries(fields.map(k=>[k,'']));
 for(const k of timeKeys)p[k]=$('add_'+k).valueAsNumber;
 if(!(lo<=p.start&&p.start<p.end&&p.end<=p.stop&&p.stop<=hi)){
  text('addError','空き範囲内で、開始 → 決着 → 終了の順に指定してください。');return
 }
 if(p.stop-p.start<1/24){text('addError','開始から終了まで1コマ以上の長さが必要です。');return}
 for(const k of ['server','receiver','winner','result'])if(schema[k])p[k]=$('add_'+k).value;
 p.service=Number($('add_service').value);
 p.rally=p.result==='d'?0:p.result==='s'?1:-1;
 if(p.result==='s'&&data.rules.input_mode!=='simple')p.win_shot_type='s';
 if((p.result==='s'&&p.server!==p.winner)||(p.result==='d'&&(p.server===p.winner||p.service!==2))||
    (p.receiver&&(p.receiver===p.server||![p.server,p.receiver].includes(p.winner)))){
  text('addError','サーバー、得点者、サーブと決まり方を確認してください。');return
 }
 $('addDialog').close();
 splicePoint(slot,{point:p,ref:null});
 $('insertPoint').focus()
};

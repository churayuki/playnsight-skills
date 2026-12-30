// Match Studio calls this after its cut, hit and caption checks. Do not use
// a point's assigned game to decide whether a tiebreak has begun.
function studioScore(input, points, groups, calc) {
  const included = points.filter(p=>p.included);
  if (!included.length || included.some(p=>!['b','r'].includes(p.winner))) {
    for (const row of calc) {
      row.bad.push('得点未確定');
      Object.assign(row,{before:['?','?'],after:['?','?'],g0:['?','?'],g1:['?','?'],num:'?'});
    }
    return ['要照合'];
  }
  const out = replayMatch(input.rules,['b','r'],input.first,included,input.transitions);
  let n=0;
  for(const [i,p] of points.entries()) {
    const row=out.rows[Math.min(n,out.rows.length-1)], g=groups[p.game], r=calc[i];
    Object.assign(r,{before:row.before.split('-'),after:row.before.split('-'),dp:row.dp,
      g0:row.gamesBefore,g1:row.gamesBefore,num:row.point});
    if(!p.included) continue;
    n++;
    r.bad.push(...row.errors);
    if(g.set!==row.set || g.game!==row.game || g.tiebreak!==row.tiebreak)
      r.bad.push('試合設定とゲーム境界・TBが不一致');
    r.g1=row.gamesAfter;
    if(row.gameWon){
      r.after=[0,0];
      r.gameWin=row.gamesAfter[0]>row.gamesBefore[0]?'b':'r';
    }else r.after=row.after.split('-');
  }
  return (out.sets.length?out.sets:[out.totals]).map(s=>s.join('–'));
}

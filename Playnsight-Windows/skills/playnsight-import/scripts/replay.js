'use strict';
// Pure replay used by review.html, finish and the QR encoder. Point scores
// are cumulative here (semi-ad reaches the deciding point at 4–4).
function replayMatch(r, ids, first, points, transitions = [], actions = []) {
  const multi = r.match_format === 'championGame', solo = r.scoring_format === 'tiebreakOnly';
  const totals = ids.map(() => 0), sets = [], tiebreaks = {}, rows = [], wins = [0,0];
  const entry = r.games_per_set - (r.win_by_two ? 0 : 1);
  let games = ids.map(()=>0), score = [0,0], server = ids.indexOf(first), gameServer = server;
  let over = false, used = 0, round = 0, champion = null, event = 0;
  const active = new Set(ids), pairs = new Map(), done = new Set();
  const close = () => { champion = null; pairs.clear(); done.clear(); };
  function closeIfDone() {
    if (champion && [...active].every(id=>id===champion || done.has(id))) close();
  }
  function controls(n) {
    while (event < actions.length && actions[event][0] === n) {
      const [,kind,id] = actions[event++];
      if (kind==='participantPaused') {
        active.delete(id);
        if (champion===id) close();
        closeIfDone();
      } else if (kind==='participantResumed') active.add(id);
      else close();
    }
  }
  controls(0);
  for (const [i,p] of points.entries()) {
    const errors = [], set = sets.length+1, game = games.reduce((a,b)=>a+b)+1;
    if (over) errors.push('終了後の得点');
    if (multi) {
      if (!champion) {champion=p.receiver; round++;}
      if (p.receiver!==champion || p.server===champion || !active.has(champion) ||
          !active.has(p.server) || done.has(p.server)) errors.push('参加者・対戦組');
      score = pairs.get(p.server) || Array(2).fill(r.champion_start_score===15 ? 1 : 0);
      pairs.set(p.server,score);
      server = ids.indexOf(p.server);
    }
    const final = !multi && r.final_set_format!=='normal' && wins.every(v=>v===r.sets_to_win-1);
    const tb = solo || final || (!multi && r.tiebreak && games.every(v=>v===entry));
    const target = final ? (r.final_set_format==='matchTb7'?7:10) : r.tb_points;
    const dp = !tb && score[0]===score[1] && score[0]===({noAd:3,semiAd:4})[r.deuce_rule];
    const label = () => score.map((v,j)=>tb?v:v>3 && v>score[1-j]?'AD':[0,15,30,40][Math.min(v,3)]).join('-');
    const row = {set:multi?round:set,game,point:score[0]+score[1]+1,before:label(),
      gamesBefore:games.slice(),dp,tiebreak:tb,expectedServer:ids[server],errors};
    const won = p.winner===p.server, k = p.result, count = p.rally;
    if (p.server!==ids[server]) errors.push('サーバー順');
    if (!ids.includes(p.winner) || (multi && ![p.server,p.receiver].includes(p.winner))) errors.push('得点者');
    if (!Number.isSafeInteger(count) || count < -1 ||
        (k==='d' ? won || p.service!==2 || count!==0 :
          count===0 || (k==='s' && (!won || count!==1)) ||
          (k && count>0 && won!==((count%2===1)==='wsl'.includes(k))))) errors.push('得点者・打数・決まり方');
    if (r.input_mode==='simple' ? !['','s','d'].includes(k) : !k) errors.push('入力モード');
    for (const [f,allowed] of Object.entries({win_shot_type:'wslfp',course:'wslfp',error_type:'ufp',ue_reason:'ud'}))
      if (p[f] && (!k || !allowed.includes(k))) errors.push(f);
    const winner = ids.indexOf(p.winner), j = multi ? Number(!won) : winner;
    const earlier = Math.max(...score)>=4;
    score[j]++; totals[winner]++;
    const gap = score[j]-score[1-j];
    let gameWon = tb ? !r.manual_end && score[j]>=target && (gap>=2 || (!final && !r.tb_win_by_two))
      : score[j]>=4 && (r.deuce_rule==='noAd' || dp || gap>=2);
    let awarded = winner;
    const t = transitions[used];
    if (t && t[0]===set && t[1]===game) {
      if (tb || multi || r.deuce_rule!=='noAd') errors.push('ゲーム移行');
      gameWon = t[2]===i+1;
      if (gameWon) {
        if ((!earlier && Math.max(...score)>=4) || score[0]!==t[4] || score[1]!==t[5]) errors.push('実測点');
        awarded=t[3]; used++;
      }
    }
    if (tb && (score[0]+score[1])%2) server=1-server;
    if (gameWon) {
      if (tb) tiebreaks[set]=score;
      games[awarded]++;
      if (multi) {done.add(p.server); closeIfDone();}
      else {server=gameServer=1-gameServer; score=[0,0];}
    }
    Object.assign(row,{gameWon,gamesAfter:games.slice(),after:gameWon?'GAME':label()});
    rows.push(row);
    if (!multi && gameWon && (tb || (games[awarded]>=r.games_per_set &&
        (!r.win_by_two || games[awarded]-games[1-awarded]>=2)))) {
      sets.push(games); games=[0,0];
      wins[awarded]++;
      over = r.session_mode!=='timedSetSession' && wins[awarded]>=r.sets_to_win;
    }
    controls(i+1);
  }
  if (used!==transitions.length) rows.at(-1).errors.push('ゲーム移行');
  if (!multi && over!==(r.end_reason==='normal')) rows.at(-1).errors.push(over?'終了条件':'試合終了前');
  if (solo) {sets.length=0; tiebreaks[1]=totals;}
  else if (multi || games.some(Boolean) || score.some(Boolean)) sets.push(games);
  return {rows,sets,totals,tiebreaks};
}
if (typeof module !== 'undefined' && require.main===module) {
  process.stdout.write(JSON.stringify(replayMatch(...JSON.parse(require('fs').readFileSync(0,'utf8')))));
}

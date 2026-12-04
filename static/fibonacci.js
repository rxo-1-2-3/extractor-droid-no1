  (function(){
    // フィボナッチ対話プレビュー：フォームの値を /api/fibo/preview に投げて結果を即表示
    var go=document.getElementById('fiboLiveGo'),form=document.getElementById('fiboLiveForm'),
        sumEl=document.getElementById('fiboLiveSummary'),
        table=document.getElementById('fiboLiveTable');
    if(!go||!form||!table) return;
    function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
    function run(){
      var p=new URLSearchParams();
      ['tf','tol','min','ratios'].forEach(function(n){
        var v=form.elements[n] && form.elements[n].value;
        if(v!==undefined && v!=='') p.set(n,v);
      });
      sumEl.textContent='計算中…';
      fetch('/api/fibo/preview?'+p.toString()).then(function(r){return r.json();}).then(function(j){
        if(j.message){
          sumEl.textContent=j.message;
          table.querySelector('tbody').innerHTML=
            '<tr><td colspan="7" class="fibo-live__empty">'+esc(j.message)+'</td></tr>';
          return;
        }
        sumEl.innerHTML='合計 '+esc(j.total_all)+'件 / 効いている '+
          esc(j.total_hit)+'件 ／ 範囲='+esc(j.timeframe)+' 許容='+esc(j.tolerance)+
          '% 最小レンジ='+esc(j.min_range)+'% 比率='+esc((j.ratios||[]).join(','));
        var rows=(j.hits||[]).map(function(h){
          var d=(h['距離(%)']==null?'':Number(h['距離(%)']).toFixed(3));
          return '<tr><td>'+esc(h['市場'])+'</td><td>'+esc(h['コード'])+'</td><td>'+esc(h['名前'])+
                 '</td><td>'+esc(h['現在値'])+'</td><td>'+esc(h['水準'])+'</td><td>'+d+'</td><td>'+esc(h['向き']||'')+'</td></tr>';
        }).join('');
        table.querySelector('tbody').innerHTML=rows||
          '<tr><td colspan="7" class="fibo-live__empty">当たった銘柄はありません（許容幅を広げてみてください）</td></tr>';
      }).catch(function(err){
        sumEl.textContent='失敗：'+String(err);
      });
    }
    form.addEventListener('submit', event => { event.preventDefault(); run(); });
  })();

const calculator = document.querySelector("#calculator");
calculator.addEventListener("submit", event => {
  event.preventDefault();
  const high = calculator.elements.high.valueAsNumber;
  const low = calculator.elements.low.valueAsNumber;
  const output = document.querySelector("#levels");
  output.replaceChildren();
  if (!Number.isFinite(high - low) || high <= low) {
    output.textContent = "高値には安値より大きい数値を入力してください。";
    return;
  }
  const rising = calculator.elements.direction.value === "up";
  for (const ratio of [0, .236, .382, .5, .618, .786, 1]) {
    const item = document.createElement("li");
    const level = rising ? high - (high - low) * ratio : low + (high - low) * ratio;
    item.textContent = `${(ratio * 100).toFixed(1)}%　${level.toLocaleString("ja-JP", {maximumFractionDigits: 8})}`;
    output.append(item);
  }
});

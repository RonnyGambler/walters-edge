const fs=require('fs'),os=require('os'),path=require('path'),assert=require('assert');
const L=require('../scripts/ledger_v2.js');
const ROOT=path.resolve(__dirname,'..'); let ok=0;
const t=(n,f)=>{try{f();ok++;console.log('ok  -',n)}catch(e){console.log('FAIL-',n,'\n   ',e.stack.split('\n').slice(0,3).join('\n    '));process.exitCode=1}};
const NOW='2026-12-23T12:00:00Z';
function fixture(){
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'wl2-')); const d=p=>path.join(root,...p.split('/'));
  fs.mkdirSync(d('docs/data/ledger'),{recursive:true}); fs.mkdirSync(d('docs/data/ledger_v2'),{recursive:true});
  fs.copyFileSync(path.join(ROOT,'docs','top5.js'),d('docs/top5.js'));
  const T5=L.loadEngine(d('docs/top5.js'));
  const mk=(id,o)=>Object.assign({id,sport:'NFL',league:'nfl',date:'2026-12-24',time:'20:00',home:'H',away:'A',side:'home',line_home:-3.5,line_real:true,margin:null,tier:'oficial',
    kickoff_utc:'2026-12-25T01:00:00Z',close:{line_home:-3.5,at:'2026-12-23T11:30:00Z'},result:{status:'pendiente'}},o||{});
  const mmN=T5.fairMargin('NFL',-3.5), mmB=T5.fairMargin('NBA',-4.5);
  const es=[
    mk('nfl|2026-12-24|H|A|20:00',{margin:mmN+4}),
    mk('late',{margin:mmN+4,kickoff_utc:'2026-12-23T10:00:00Z',date:'2026-12-23',result:{status:'ganada'}}),
    mk('none',{side:'none',margin:null}),
    mk('mlb',{sport:'MLB',league:'mlb',line_home:-1.5,margin:2.5}),mk('soc',{sport:'SOC',league:'epl',home:'A',away:'B',line_home:-0.5,margin:1.2}),
    mk('nba',{sport:'NBA',league:'nba',line_home:-4.5,margin:mmB+0.5}),
    mk('a1',{kickoff_utc:'2026-12-21T20:00:00Z',date:'2026-12-21',margin:7,close:{line_home:-3,at:'2026-12-21T19:50:00Z'},result:{status:'ganada',clv_pts:0.5}}),
    mk('a2',{kickoff_utc:'2026-12-21T20:00:00Z',date:'2026-12-21',margin:7,close:{line_home:-4,at:'2026-12-21T19:35:00Z'},result:{status:'perdida',clv_pts:-0.5}}),
    mk('a3',{kickoff_utc:'2026-12-21T20:00:00Z',date:'2026-12-21',margin:7,result:{status:'perdida',clv_pts:0}})];
  fs.writeFileSync(d('docs/data/ledger/2026-12.json'),JSON.stringify({month:'2026-12',entries:es}));
  fs.writeFileSync(d('docs/data/ledger_v2/2026-12.json'),JSON.stringify({month:'2026-12',stamps:{
    a1:{ver:'2.0.0',ok:true,ev:.03,odds:1.91,p:.54,units:1,bet:true},a2:{ver:'2.0.0',ok:true,ev:.03,odds:1.91,p:.54,units:1,bet:true},a3:{ver:'2.0.0',ok:true,ev:.01,odds:1.91,p:.52,units:0,bet:false}}}));
  const games=[],teams=['A','B','C','D','E','F'];
  for(let i=0;i<60;i++){const h=teams[i%6],a=teams[(i+1+(i%5))%6];if(h!==a)games.push(['2026-0'+(1+i%9)+'-0'+(1+i%8)+'T12:00Z',h,a,(i*7)%4,(i*5)%3]);}
  const epl={};games.forEach((g,i)=>epl['g'+i]=g);
  fs.writeFileSync(d('docs/data/results.json'),JSON.stringify({epl}));
  fs.writeFileSync(d('docs/data/slate.json'),JSON.stringify({games:[]}));
  return {root,d};
}
const f=fixture();
t('sella antes del inicio, no después, no "none"',()=>{
  const {stamps}=L.run({root:f.root,now:NOW});
  assert.ok(stamps['nfl|2026-12-24|H|A|20:00'].ok,'NFL sellado'); assert.ok(stamps['nfl|2026-12-24|H|A|20:00'].bet,'NFL apostaría'); assert.ok(stamps['nfl|2026-12-24|H|A|20:00'].units>=0.5&&stamps['nfl|2026-12-24|H|A|20:00'].units<=2);
  assert.strictEqual(stamps['late'],undefined,'ya empezado: no se sella'); assert.strictEqual(stamps['none'],undefined);
  assert.strictEqual(stamps['mlb'].ok,false); assert.strictEqual(stamps['mlb'].bet,false,'MLB sin histórico: no inventa'); assert.ok(/hist/.test(stamps['mlb'].miss));assert.ok(stamps['soc'].ok&&isFinite(stamps['soc'].ev),'fútbol con histórico se evalúa');
  assert.strictEqual(stamps['nba'].bet,false,'ventaja mínima ⇒ no apostaría')});
t('idempotente: segunda ejecución no cambia sellos',()=>{
  const p=path.join(f.root,'docs/data/ledger_v2/2026-12.json'),a=fs.readFileSync(p,'utf8');
  L.run({root:f.root,now:'2026-12-23T12:30:00Z'}); assert.strictEqual(fs.readFileSync(p,'utf8'),a)});
t('resumen: acierto, unidades, ROI y CLV fresco',()=>{
  const s=JSON.parse(fs.readFileSync(path.join(f.root,'docs/data/ledger_v2_summary.json'),'utf8')),b=s.apostaria;
  assert.strictEqual(b.liquidados,2);assert.strictEqual(b.ganadas,1);assert.strictEqual(b.perdidas,1);assert.strictEqual(b.acierto,0.5);
  assert.strictEqual(b.unidades_apostadas,2);assert.ok(Math.abs(b.pnl_unidades-(-0.09))<1e-9);assert.ok(Math.abs(b.roi_pct-(-4.5))<1e-9);
  assert.strictEqual(b.clv_n,2);assert.strictEqual(b.clv_medio_pts,0);assert.strictEqual(b.clv_fresco_n,1);assert.strictEqual(b.clv_fresco_pts,0.5);
  assert.strictEqual(s.no_apostaria.liquidados,1);assert.ok(s.pendientes_apostaria>=1);assert.ok(s.reglas.length>=4)});
t('wilson',()=>{const w=L.wilson(50,100);assert.ok(w[0]<0.5&&w[1]>0.5);assert.deepStrictEqual(L.wilson(0,0),[null,null])});
t('no modifica los archivos del registro Python',()=>{
  const before=fs.readFileSync(path.join(f.root,'docs/data/ledger/2026-12.json'),'utf8');L.run({root:f.root,now:NOW});assert.strictEqual(fs.readFileSync(path.join(f.root,'docs/data/ledger/2026-12.json'),'utf8'),before)});
console.log('\n'+ok+' pruebas OK');

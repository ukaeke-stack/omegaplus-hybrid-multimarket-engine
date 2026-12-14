const fixtures=[
{id:"fx-101",home:"Northbridge FC",away:"Harbour Athletic",competition:"Premier Division",country:"England",kickoff:"18:30",date:"2026-12-15",status:"scheduled",venue:"Northbridge Ground"},
{id:"fx-102",home:"Kingsport United",away:"Riverside Town",competition:"Premier Division",country:"England",kickoff:"20:00",date:"2026-12-15",status:"scheduled",venue:"Kingsport Arena"},
{id:"fx-103",home:"Eastvale City",away:"Mountain Rovers",competition:"Continental Cup",country:"Spain",kickoff:"19:45",date:"2026-12-15",status:"scheduled",venue:"Eastvale Park"},
{id:"fx-104",home:"Lakeside SC",away:"Metro Stars",competition:"National League",country:"Nigeria",kickoff:"16:00",date:"2026-12-16",status:"scheduled",venue:"Lakeside Stadium"},
{id:"fx-105",home:"Redcliff FC",away:"Westport FC",competition:"Continental Cup",country:"Spain",kickoff:"21:00",date:"2026-12-16",status:"scheduled",venue:"Redcliff Arena"},
{id:"fx-106",home:"Southgate Athletic",away:"Oldcastle",competition:"Premier Division",country:"England",kickoff:"17:30",date:"2026-12-16",status:"live",venue:"Southgate Ground"}
];
const selected=new Set(),$=id=>document.getElementById(id);
const names={overview:"Overview",fixtures:"Fixtures",predictions:"Prediction Centre",builder:"Multi-Match Builder",command:"Command Centre"},storeKey="omegaplus.research-set.v1";
function loadSelection(){try{const saved=JSON.parse(sessionStorage.getItem(storeKey)||"[]");saved.filter(id=>fixtures.some(f=>f.id===id)).forEach(id=>selected.add(id));}catch(_){try{sessionStorage.removeItem(storeKey);}catch(__){}}}
function saveSelection(){try{sessionStorage.setItem(storeKey,JSON.stringify([...selected]));}catch(_){}}
function go(view){if(!names[view])return;document.querySelectorAll(".view").forEach(x=>x.classList.toggle("active",x.id==="view-"+view));document.querySelectorAll(".nav-item").forEach(x=>x.classList.toggle("active",x.dataset.view===view));$("page-name").textContent=names[view];$("menu-toggle").setAttribute("aria-expanded","false");document.querySelector(".sidebar").classList.remove("open");if(view==="builder")renderSelected();window.scrollTo({top:0,behavior:"smooth"});}
function row(f){const on=selected.has(f.id);return `<article class="fixture-row"><button class="fixture-open" data-detail="${f.id}" aria-label="View details for ${f.home} versus ${f.away}"><div class="fixture-main"><b>${f.home} <span style="color:#8294aa">vs</span> ${f.away}</b><small>${f.competition} · ${f.country} · ${f.date}</small></div></button><div class="fixture-meta">${f.kickoff} WAT<small>Kick-off</small></div><div class="fixture-status">${f.status}</div><button class="select-fixture ${on?"selected":""}" data-select="${f.id}">${on?"✓ Added":"+ Add to set"}</button></article>`;}
function filteredFixtures(){const q=$("fixture-search").value.trim().toLowerCase(),comp=$("competition-filter").value,country=$("country-filter").value,status=$("status-filter").value,date=$("date-filter").value;return fixtures.filter(f=>(!q||[f.home,f.away,f.competition,f.country].join(" ").toLowerCase().includes(q))&&(!comp||f.competition===comp)&&(!country||f.country===country)&&(!status||f.status===status)&&(!date||f.date===date));}
function renderFixtures(){const list=filteredFixtures();$("all-fixtures").innerHTML=list.length?list.map(row).join(""):'<div class="empty-state">No sample fixtures match these filters.</div>';$("result-count").textContent=list.length+" sample fixtures";const detail=$("fixture-detail");if(!detail.hidden&&!list.some(f=>f.id===detail.dataset.fixtureId))detail.hidden=true;}
function renderSelected(){const list=fixtures.filter(f=>selected.has(f.id));$("selected-fixtures").innerHTML=list.length?list.map(row).join(""):'<div class="empty-state">No fixtures selected. Open Fixture Discovery and add fixtures to this research set.</div>';$("builder-total").textContent=list.length;$("builder-subtitle").textContent=list.length?list.length+" fixture(s) in this session.":"No fixtures selected yet.";$("slip-count").textContent=list.length;$("overview-selections").textContent=String(list.length).padStart(2,"0");}
function renderOverview(){$("overview-fixtures").innerHTML=fixtures.slice(0,3).map(row).join("");$("fixture-count").textContent=fixtures.length;}
function showDetail(id){const f=fixtures.find(item=>item.id===id);if(!f)return;const panel=$("fixture-detail");panel.dataset.fixtureId=id;panel.hidden=false;panel.innerHTML=`<div class="detail-heading"><div><span class="eyebrow">FIXTURE DETAILS · SAMPLE RECORD</span><h2>${f.home} vs ${f.away}</h2><p>${f.competition} · ${f.country}</p></div><button class="text-button" data-close-detail>Close ×</button></div><div class="detail-grid"><div><small>Date</small><b>${f.date}</b></div><div><small>Kick-off</small><b>${f.kickoff} WAT</b></div><div><small>Status</small><b>${f.status}</b></div><div><small>Venue (illustrative)</small><b>${f.venue}</b></div></div><p class="detail-warning">Illustrative sample only. Team, venue, competition, date and status are not verified fixture information.</p><button class="button button-primary" data-select="${f.id}">${selected.has(f.id)?"Remove from research set":"Add to research set"}</button>`;}
function toggle(id){if(!fixtures.some(f=>f.id===id))return;if(selected.has(id))selected.delete(id);else selected.add(id);saveSelection();renderFixtures();renderSelected();renderOverview();if($("fixture-detail").dataset.fixtureId===id)showDetail(id);}
function runCommand(raw){const value=raw.trim().toLowerCase(),map=[["fixture","fixtures"],["prediction","predictions"],["forecast","predictions"],["builder","builder"],["multi-match","builder"],["overview","overview"],["dashboard","overview"]],match=map.find(([word])=>value.includes(word));if(match){$("command-feedback").textContent="Opening "+names[match[1]]+".";go(match[1]);}else $("command-feedback").textContent="Command not recognised. Try one of the examples below.";}
document.addEventListener("click",e=>{const nav=e.target.closest("[data-view]");if(nav){go(nav.dataset.view);return;}const target=e.target.closest("[data-go]");if(target){go(target.dataset.go);return;}const pick=e.target.closest("[data-select]");if(pick){toggle(pick.dataset.select);return;}const detail=e.target.closest("[data-detail]");if(detail){showDetail(detail.dataset.detail);return;}if(e.target.closest("[data-close-detail]")){$("fixture-detail").hidden=true;return;}const cmd=e.target.closest("[data-command]");if(cmd)runCommand(cmd.dataset.command);});
["fixture-search","competition-filter","country-filter","status-filter","date-filter"].forEach(id=>$(id).addEventListener(id==="fixture-search"?"input":"change",renderFixtures));
$("select-visible").addEventListener("click",()=>{filteredFixtures().forEach(f=>selected.add(f.id));saveSelection();renderFixtures();renderSelected();renderOverview();});
$("clear-visible").addEventListener("click",()=>{filteredFixtures().forEach(f=>selected.delete(f.id));saveSelection();renderFixtures();renderSelected();renderOverview();});
$("clear-selections").addEventListener("click",()=>{selected.clear();saveSelection();renderSelected();renderFixtures();renderOverview();});
$("run-command").addEventListener("click",()=>runCommand($("command-input").value));
$("command-input").addEventListener("keydown",e=>{if(e.key==="Enter")runCommand(e.target.value);});
$("menu-toggle").addEventListener("click",()=>{document.querySelector(".sidebar").classList.toggle("open");$("menu-toggle").setAttribute("aria-expanded",String(document.querySelector(".sidebar").classList.contains("open")));});
loadSelection();renderOverview();renderFixtures();renderSelected();


// APP-3 Prediction Centre: request configuration and honest offline state.
function initPredictionCentre(){
 const fixture=$("forecast-fixture"),status=$("forecast-request-status");
 if(!fixture||!status)return;
 fixture.innerHTML=fixtures.map(f=>`<option value="${f.id}">${f.home} vs ${f.away} — ${f.date} (${f.country}) · SAMPLE</option>`).join("");
 $("check-forecast-readiness").addEventListener("click",()=>{
  const f=fixtures.find(item=>item.id===fixture.value),market=$("forecast-market").value;
  status.className="request-status blocked";
  status.innerHTML=`<b>Blocked — no forecast service configured</b><span>Selected fixture: ${f?f.home+" vs "+f.away:"Not selected"}</span><span>Market key: ${market}</span><span>No request was sent. No forecast, probability or confidence value was generated.</span>`;
 });
 $("reset-forecast").addEventListener("click",()=>{
  fixture.selectedIndex=0;$("forecast-market").selectedIndex=0;
  status.className="request-status";status.textContent="No request has been submitted.";
 });
}
initPredictionCentre();

var n=+(localStorage.getItem("v")||0)+1;
localStorage.setItem("v",n);
var el=document.getElementById("c");
el.textContent="Você abriu este app "+n+" vez(es) — usuário "+(window.m3d?m3d.user:"?")+" em "+(window.m3d?m3d.kind:"?");
document.getElementById("r").onclick=function(){localStorage.setItem("v",0);el.textContent="Zerado"};
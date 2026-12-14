// Banner de publicidad en las páginas para buscadores (concierto y sala).
// Misma lógica que la agenda (app.html): el anunciante del día según la fecha de
// Madrid y, si no hay, un cartel propio «Anúnciate aquí». Sale de /patrocinios.json,
// que se genera solo con las imágenes de patrocinios/. Sin cookies ni terceros.
(function(){
  var huecos=document.querySelectorAll('[data-patro]');
  if(!huecos.length||!window.fetch)return;
  function hoyMadrid(){
    var n=new Date(new Date().toLocaleString('en-US',{timeZone:'Europe/Madrid'}));
    return n.getFullYear()+'-'+String(n.getMonth()+1).padStart(2,'0')+'-'+String(n.getDate()).padStart(2,'0');
  }
  function rota(l,iso){var n=0;for(var k=0;k<iso.length;k++)n+=iso.charCodeAt(k);return l[n%l.length];}
  function trk(n,d){try{if(window.umami&&typeof umami.track==='function')umami.track(n,d);}catch(e){}}
  function esc(s){return String(s||'').replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
  var correo=['pinplan','.','eventos','@','gmail','.','com'].join('');
  fetch('/patrocinios.json?_='+Date.now()).then(function(r){return r.ok?r.json():{};}).then(function(j){
    var iso=hoyMadrid(),ciudad=(document.body&&document.body.getAttribute('data-ciudad'))||'zaragoza';
    var act=((j&&j.patrocinios)||[]).filter(function(p){return p&&p.imagen&&p.url&&p.desde<=iso&&iso<=p.hasta&&((p.ciudad||'zaragoza')===ciudad||p.ciudad==='global');});
    var gen=((j&&j.genericos)||[]).filter(function(g){return g&&g.imagen;});
    var p=act.length?rota(act,iso):(gen.length?rota(gen,iso):null);
    if(!p)return;
    var propio=!act.length;
    huecos.forEach(function(h){
      var pagina=h.getAttribute('data-patro');
      var a=document.createElement('a');a.className='patro';
      if(propio){
        a.href='mailto:'+correo+'?subject=PinPlan - Publicidad';
        a.innerHTML='<img alt="Anúnciate en esta agenda: un banner al día" loading="lazy" src="/'+esc(p.imagen)+'">';
        a.addEventListener('click',function(){trk('cta-publicidad',{origen:'banner-'+pagina,id:p.id});});
      }else{
        a.href=p.url;a.target='_blank';a.rel='sponsored noopener';
        a.innerHTML='<span class="patro-tag">Publicidad</span><img alt="'+esc(p.alt||'Publicidad')+'" loading="lazy" src="/'+esc(p.imagen)+'">';
        a.addEventListener('click',function(){trk('patrocinio-clic',{id:p.id,dia:iso,pagina:pagina});});
        if('IntersectionObserver' in window){
          var io=new IntersectionObserver(function(es){es.forEach(function(e){
            if(e.isIntersecting){trk('patrocinio-visto',{id:p.id,dia:iso,pagina:pagina});io.disconnect();}
          });},{threshold:.5});
          io.observe(a);
        }
      }
      h.appendChild(a);
    });
  }).catch(function(){});
})();

// 2026-12-02 - voca-web - 화면 효과: 로딩 화면, 페이지 전환, 배경 그리드·입자, 카드 빛 따라가기
// 파일 위치: static/fx.js
// 외부 라이브러리 없이 순수 JS만 쓴다. 서버 통신(fetch)은 이 파일에 없다.
"use strict";

(function () {
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ── 로딩 화면: 페이지가 준비되면 걷는다. JS가 없어도 CSS 애니메이션이 스스로 걷는다.
  var boot = document.getElementById("boot");
  function hideBoot() {
    if (boot) { boot.classList.add("done"); }
  }
  if (document.readyState === "complete") {
    setTimeout(hideBoot, 150);
  } else {
    window.addEventListener("load", function () { setTimeout(hideBoot, 350); });
  }

  // ── 페이지 전환: 같은 사이트 안의 링크를 누르면 잠깐 흐려진 뒤 이동한다.
  document.addEventListener("click", function (event) {
    var link = event.target.closest ? event.target.closest("a[href]") : null;
    if (!link || reduceMotion) { return; }
    var sameSite = link.origin === window.location.origin;
    var plainClick = !event.metaKey && !event.ctrlKey && !event.shiftKey && event.button === 0;
    var notNewTab = !link.target || link.target === "_self";
    var notHashOnly = link.pathname !== window.location.pathname || link.search !== window.location.search;
    if (sameSite && plainClick && notNewTab && notHashOnly) {
      event.preventDefault();
      document.body.classList.add("leaving");
      setTimeout(function () { window.location.href = link.href; }, 180);
    }
  });
  window.addEventListener("pageshow", function () { document.body.classList.remove("leaving"); });

  // ── 카드 위에서 마우스를 따라 빛이 움직이게 한다(CSS 변수 --mx, --my).
  document.addEventListener("mousemove", function (event) {
    var card = event.target.closest ? event.target.closest(".card") : null;
    if (!card) { return; }
    var box = card.getBoundingClientRect();
    card.style.setProperty("--mx", (event.clientX - box.left) + "px");
    card.style.setProperty("--my", (event.clientY - box.top) + "px");
  });

  // ── 배경: 움직이는 그리드와 떠다니는 입자
  var canvas = document.getElementById("fx-bg");
  if (!canvas || !canvas.getContext) { return; }
  var ctx = canvas.getContext("2d");
  var width = 0;
  var height = 0;
  var dots = [];
  var offset = 0;
  var GRID = 56;
  var COLORS = ["57,255,136", "47,139,255", "155,92,255"];

  function resize() {
    var ratio = Math.min(window.devicePixelRatio || 1, 2);
    width = window.innerWidth;
    height = window.innerHeight;
    canvas.width = Math.floor(width * ratio);
    canvas.height = Math.floor(height * ratio);
    canvas.style.width = width + "px";
    canvas.style.height = height + "px";
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    var count = Math.max(18, Math.min(60, Math.floor(width / 28)));
    dots = [];
    for (var i = 0; i < count; i += 1) {
      dots.push({
        x: Math.random() * width,
        y: Math.random() * height,
        r: 0.8 + Math.random() * 1.8,
        vy: 0.08 + Math.random() * 0.25,
        vx: (Math.random() - 0.5) * 0.15,
        c: COLORS[i % COLORS.length],
        p: Math.random() * Math.PI * 2
      });
    }
  }

  function drawGrid() {
    ctx.lineWidth = 1;
    ctx.strokeStyle = "rgba(47,139,255,0.07)";
    ctx.beginPath();
    for (var x = -GRID + (offset % GRID); x < width; x += GRID) {
      ctx.moveTo(x, 0);
      ctx.lineTo(x, height);
    }
    for (var y = -GRID + ((offset * 0.6) % GRID); y < height; y += GRID) {
      ctx.moveTo(0, y);
      ctx.lineTo(width, y);
    }
    ctx.stroke();
  }

  function drawDots(time) {
    for (var i = 0; i < dots.length; i += 1) {
      var d = dots[i];
      d.y -= d.vy;
      d.x += d.vx;
      if (d.y < -4) { d.y = height + 4; d.x = Math.random() * width; }
      if (d.x < -4) { d.x = width + 4; }
      if (d.x > width + 4) { d.x = -4; }
      var alpha = 0.35 + 0.35 * Math.sin(time / 900 + d.p);
      ctx.beginPath();
      ctx.fillStyle = "rgba(" + d.c + "," + alpha.toFixed(2) + ")";
      ctx.shadowColor = "rgba(" + d.c + ",0.9)";
      ctx.shadowBlur = 8;
      ctx.arc(d.x, d.y, d.r, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.shadowBlur = 0;
  }

  function frame(time) {
    ctx.clearRect(0, 0, width, height);
    drawGrid();
    drawDots(time);
    offset += 0.25;
    if (!document.hidden) { window.requestAnimationFrame(frame); }
  }

  resize();
  window.addEventListener("resize", resize);
  if (reduceMotion) {
    drawGrid();       // 움직임을 줄이는 설정이면 정지 화면만 한 번 그린다
    drawDots(0);
  } else {
    window.requestAnimationFrame(frame);
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) { window.requestAnimationFrame(frame); }
    });
  }
})();

// 2026-12-02 - voca-web - 즐겨찾기 토글과 대시보드 값 새로고침 (서버 API 호출)
// 파일 위치: static/app.js
// 주소 규칙(R-04): fetch 는 호출하는 자리에 "/api/..." 문자열을 그대로 쓴다.
"use strict";

(function () {
  // ── 즐겨찾기 ★: 눌러도 페이지가 새로고침되지 않게 한다. JS 가 없으면 폼 전송으로 같은 일을 한다.
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form.classList || !form.classList.contains("fav-form")) { return; }
    event.preventDefault();
    var button = form.querySelector(".fav-btn");
    var wordId = Number(button.getAttribute("data-fav"));
    button.disabled = true;
    fetch("/api/favorites", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ word_id: wordId })
    })
      .then(function (response) {
        if (!response.ok) { throw new Error("favorite failed"); }
        return response.json();
      })
      .then(function (data) {
        // 같은 단어의 별이 화면에 여러 개여도(오늘의 단어 등) 함께 바꾼다.
        document.querySelectorAll('.fav-btn[data-fav="' + data.word_id + '"]').forEach(function (star) {
          star.classList.toggle("on", data.favorite);
          star.setAttribute("aria-pressed", data.favorite ? "true" : "false");
          star.classList.remove("pop");
          void star.offsetWidth;   // 애니메이션을 다시 켜기 위한 리플로우
          star.classList.add("pop");
        });
        var counter = document.querySelector('[data-bind="favorites"]');
        if (counter) { counter.textContent = String(data.count); }
      })
      .catch(function () {
        form.submit();   // API 가 실패하면 폼 전송으로 되돌린다
      })
      .then(function () { button.disabled = false; });
  });

  // ── 대시보드: 값에 data-bind / data-ring 이 달린 곳만 서버 값으로 다시 맞춘다.
  function pick(source, path) {
    return path.split(".").reduce(function (value, key) {
      return value === undefined || value === null ? undefined : value[key];
    }, source);
  }

  function refreshDashboard() {
    if (!document.querySelector("[data-bind], [data-ring]")) { return; }
    fetch("/api/dashboard")
      .then(function (response) { return response.json(); })
      .then(function (data) {
        data.level_left = data.level_size - data.level_xp;
        document.querySelectorAll("[data-bind]").forEach(function (node) {
          var value = pick(data, node.getAttribute("data-bind"));
          if (value !== undefined) { node.textContent = String(value); }
        });
        document.querySelectorAll("[data-ring]").forEach(function (node) {
          var value = pick(data, node.getAttribute("data-ring"));
          if (value !== undefined) { node.style.setProperty("--p", String(value)); }
        });
        document.querySelectorAll("[data-width]").forEach(function (node) {
          var value = pick(data, node.getAttribute("data-width"));
          if (value !== undefined) { node.style.width = value + "%"; }
        });
      })
      .catch(function () { /* 서버 렌더링된 값이 이미 보이므로 조용히 둔다 */ });
  }

  // 뒤로 가기 등으로 캐시된 화면이 다시 보일 때도 최신 값으로 맞춘다.
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) { refreshDashboard(); }
  });
})();

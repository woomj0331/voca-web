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

  // ── 숫자 카운트업: 대시보드의 숫자가 0 에서 올라가며 나타난다(움직임 줄이기 설정이면 건너뛴다).
  function countUp(node) {
    var target = parseInt(node.textContent, 10);
    if (isNaN(target) || target <= 0 || String(target) !== node.textContent.trim()) { return; }
    var started = null;
    function step(now) {
      if (started === null) { started = now; }
      var t = Math.min((now - started) / 700, 1);
      var eased = 1 - Math.pow(1 - t, 3);
      node.textContent = String(Math.round(target * eased));
      if (t < 1) { window.requestAnimationFrame(step); } else { node.textContent = String(target); }
    }
    node.textContent = "0";
    window.requestAnimationFrame(step);
  }
  if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    document.querySelectorAll("[data-bind]").forEach(countUp);
  }

  // ── 키보드 단축키: 스페이스 = 카드 뒤집기, → = 다음 카드, 1~4 = 객관식 보기 고르기
  document.addEventListener("keydown", function (event) {
    var tag = event.target && event.target.tagName ? event.target.tagName.toLowerCase() : "";
    if (tag === "input" && event.target.type !== "checkbox" && event.target.type !== "radio") { return; }
    if (tag === "textarea" || tag === "select" || event.ctrlKey || event.metaKey || event.altKey) { return; }
    var flip = document.getElementById("flip");
    if (event.key === " " && flip) {
      event.preventDefault();
      flip.checked = !flip.checked;
    } else if (event.key === "ArrowRight" && document.getElementById("study-next")) {
      document.getElementById("study-next").click();
    } else if (/^[1-4]$/.test(event.key)) {
      var choices = document.querySelectorAll('input[name="response"][type="radio"]');
      var pick = choices[Number(event.key) - 1];
      if (pick) { pick.checked = true; pick.focus(); }
    }
  });

  // ── 비밀번호 보기/숨기기: 버튼은 JS 가 있을 때만 나타난다(없어도 폼은 그대로 동작한다).
  document.querySelectorAll(".pw-toggle").forEach(function (button) {
    button.hidden = false;
    button.addEventListener("click", function () {
      var input = button.parentNode.querySelector("input");
      var showing = input.type === "password";
      input.type = showing ? "text" : "password";
      button.textContent = showing ? "숨기기" : "보기";
      button.setAttribute("aria-label", showing ? "비밀번호 숨기기" : "비밀번호 보기");
      input.focus();
    });
  });

  // 뒤로 가기 등으로 캐시된 화면이 다시 보일 때도 최신 값으로 맞춘다.
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) { refreshDashboard(); }
  });
})();

/* ShortLoop Studio — small, dependency-free site script */
(() => {
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* Sticky header shadow */
  const header = document.querySelector('.site-header');
  const onScroll = () => {
    if (!header) return;
    header.classList.toggle('scrolled', window.scrollY > 8);
  };
  onScroll();
  window.addEventListener('scroll', onScroll, { passive: true });

  /* Reveal on scroll */
  const revealEls = [...document.querySelectorAll('[data-reveal]')];
  if (reduceMotion || !('IntersectionObserver' in window)) {
    revealEls.forEach((el) => el.classList.add('is-visible'));
  } else {
    revealEls.forEach((el) => {
      const siblings = [...(el.parentElement?.children || [])].filter((c) => c.hasAttribute('data-reveal'));
      const i = Math.max(0, siblings.indexOf(el));
      el.style.transitionDelay = `${Math.min(i, 5) * 70}ms`;
    });
    const revealObserver = new IntersectionObserver((entries, obs) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-visible');
          obs.unobserve(entry.target);
        }
      });
    }, { threshold: 0.04, rootMargin: '0px 0px -2% 0px' });
    revealEls.forEach((el) => revealObserver.observe(el));
  }

  /* Hero videos: play while visible, respect the sound toggle */
  const heroVideos = [...document.querySelectorAll('.phone-video')];
  if ('IntersectionObserver' in window && !reduceMotion) {
    const videoObserver = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        const v = entry.target;
        if (entry.isIntersecting) {
          if (!v.dataset.userPaused) v.play().catch(() => {});
        } else {
          v.pause();
        }
      });
    }, { threshold: 0.2 });
    heroVideos.forEach((v) => videoObserver.observe(v));
  }

  /* Work videos: autoplay muted in view until the visitor touches the controls */
  const workVideos = [...document.querySelectorAll('.work-video')];
  if ('IntersectionObserver' in window && !reduceMotion && workVideos.length) {
    workVideos.forEach((v) => {
      const markInteraction = () => { v.dataset.userInteracted = '1'; };
      v.addEventListener('pointerdown', markInteraction);
      v.addEventListener('keydown', markInteraction);
    });
    const workObserver = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        const v = entry.target;
        if (v.dataset.userInteracted) return;
        if (entry.isIntersecting) {
          v.muted = true;
          v.play().catch(() => {});
        } else {
          v.pause();
        }
      });
    }, { threshold: 0.45 });
    workVideos.forEach((v) => workObserver.observe(v));
  }

  /* Sound on/off for the hero sample */
  document.querySelectorAll('.sound-toggle').forEach((btn) => {
    const phone = btn.closest('.phone');
    const video = phone?.querySelector('video');
    if (!video) return;
    const label = btn.querySelector('.sound-label');
    const icon = btn.querySelector('.sound-icon');
    btn.addEventListener('click', () => {
      const turnOn = video.muted;
      video.muted = !turnOn;
      if (turnOn) {
        video.volume = 1;
        video.play().catch(() => {});
      }
      btn.setAttribute('aria-pressed', String(turnOn));
      btn.setAttribute('aria-label', turnOn ? 'Turn sound off for sample video' : 'Turn sound on for sample video');
      if (label) label.textContent = turnOn ? 'Sound off' : 'Sound on';
      if (icon) icon.textContent = turnOn ? '♫' : '♪';
    });
  });

  /* Copy email */
  document.querySelectorAll('.copy-btn').forEach((btn) => {
    const email = btn.dataset.copy || '';
    let timer = null;
    const original = btn.textContent;
    const showCopied = () => {
      btn.classList.add('is-copied');
      btn.textContent = 'Copied ✓';
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => {
        btn.classList.remove('is-copied');
        btn.textContent = original;
      }, 2200);
    };
    btn.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(email);
        showCopied();
      } catch (err) {
        const ta = document.createElement('textarea');
        ta.value = email;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        try {
          document.execCommand('copy');
          showCopied();
        } catch (e) {
          window.prompt('Copy this email address:', email);
        }
        ta.remove();
      }
    });
  });
})();

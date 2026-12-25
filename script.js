/* MOBA TACTIC — Main Script (lean, mobile-friendly, 60fps) */

document.addEventListener('DOMContentLoaded', () => {
    // Navbar scroll state
    const navbar = document.getElementById('navbar');
    const onScroll = () => {
        if (navbar) navbar.classList.toggle('scrolled', window.scrollY > 24);
    };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });

    // Mobile drawer
    const mobileToggle = document.getElementById('mobileToggle');
    const mobileMenu = document.getElementById('mobileMenu');
    if (mobileToggle && mobileMenu) {
        mobileToggle.addEventListener('click', () => {
            const open = mobileMenu.classList.toggle('active');
            mobileToggle.classList.toggle('active', open);
            mobileToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
        });
        mobileMenu.querySelectorAll('a').forEach((link) => {
            link.addEventListener('click', () => {
                mobileMenu.classList.remove('active');
                mobileToggle.classList.remove('active');
                mobileToggle.setAttribute('aria-expanded', 'false');
            });
        });
    }

    // Reveal on scroll (IntersectionObserver)
    const revealEls = document.querySelectorAll('[data-aos]');
    if ('IntersectionObserver' in window) {
        const io = new IntersectionObserver(
            (entries) => {
                entries.forEach((entry) => {
                    if (entry.isIntersecting) {
                        const delay = Number(entry.target.getAttribute('data-aos-delay') || 0);
                        if (delay > 0) entry.target.style.transitionDelay = `${delay}ms`;
                        entry.target.classList.add('aos-animate');
                        io.unobserve(entry.target);
                    }
                });
            },
            { threshold: 0.12 }
        );
        revealEls.forEach((el) => io.observe(el));
    } else {
        revealEls.forEach((el) => el.classList.add('aos-animate'));
    }

    // Animated counters
    const statEls = document.querySelectorAll('.stat-number');
    if (statEls.length && 'IntersectionObserver' in window) {
        const countIO = new IntersectionObserver(
            (entries) => {
                entries.forEach((entry) => {
                    if (!entry.isIntersecting) return;
                    const el = entry.target;
                    const target = Number(el.getAttribute('data-target') || 0);
                    const duration = 900;
                    const start = performance.now();
                    const tick = (now) => {
                        const t = Math.min(1, (now - start) / duration);
                        const eased = 1 - Math.pow(1 - t, 3);
                        el.textContent = String(Math.round(target * eased));
                        if (t < 1) requestAnimationFrame(tick);
                    };
                    requestAnimationFrame(tick);
                    countIO.unobserve(el);
                });
            },
            { threshold: 0.35 }
        );
        statEls.forEach((el) => countIO.observe(el));
    }

    // FAQ accordion
    document.querySelectorAll('.faq-item').forEach((item) => {
        const btn = item.querySelector('.faq-question');
        if (!btn) return;
        btn.addEventListener('click', () => {
            const wasActive = item.classList.contains('active');
            document.querySelectorAll('.faq-item').forEach((i) => i.classList.remove('active'));
            if (!wasActive) item.classList.add('active');
        });
    });

    // Smooth scroll for anchor links
    document.querySelectorAll('a[href^="#"]').forEach((anchor) => {
        anchor.addEventListener('click', (e) => {
            const href = anchor.getAttribute('href');
            if (!href || href === '#') return;
            const target = document.querySelector(href);
            if (!target) return;
            e.preventDefault();
            const top = target.getBoundingClientRect().top + window.scrollY - 78;
            window.scrollTo({ top, behavior: 'smooth' });
        });
    });

    // Highlight Android CTA subtly when visited from Android
    if (/Android/i.test(navigator.userAgent)) {
        const meta = document.getElementById('androidHeroMeta');
        if (meta) meta.textContent = 'Detectado Android · v0.1.54 · ~83 MB';
    }
});

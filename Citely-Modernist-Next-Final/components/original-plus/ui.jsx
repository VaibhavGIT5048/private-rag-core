import {OPEN_SIGNUP} from "@/config";
import NextLink from "next/link";
import {asset} from "@/lib/config";
import React, { useEffect, useRef } from "react";
import { motion, useReducedMotion } from "framer-motion";
import {
  ArrowUpRight,
  ArrowRight,
  X,
  BookOpen,
  Sun,
  Moon,
  Check,
  ChevronDown,
} from "lucide-react";
export function Link({ to = "/", children, className = "", ...props }) {
 if(OPEN_SIGNUP && to==='/try-demo') {to='/signin/?mode=signup'; children=typeof children==='string'?'Sign up':children;}
 if(to.startsWith('/chat/')) return <a href={asset('/demo.html')} className={className} {...props}>{children}</a>;
 const route = to === '/workspace' || to === '/library' ? '/home/' : to.includes('?') || to.endsWith('/') ? to : to+'/';
 return <NextLink href={route} className={className} {...props}>{children}</NextLink>;
}
export function Logo(){return <Link to="/" className="logo original-logo" aria-label="Citely home"><img className="theme-light" src={asset("/original/assets/brand/citely-02-evidence-accent.svg")} alt="Citely"/><img className="theme-dark" src={asset("/original/assets/brand/citely-03-night.svg")} alt="Citely"/></Link>;}
export function Button({ children, variant = "", className = "", ...props }) {
  return (
    <button className={`button ${variant} ${className}`} {...props}>
      {children}
    </button>
  );
}
export function IconButton({ icon: Icon, label, ...props }) {
  return (
    <button className="icon-button" aria-label={label} title={label} {...props}>
      <Icon size={18} />
    </button>
  );
}
export function Badge({ children }) {
  return <span className="badge">{children}</span>;
}
export function Modal({ title, children, onClose, wide = false }) {
  const ref = useRef();
  const reduce = useReducedMotion();
  useEffect(() => {
    const previous = document.activeElement;
    const el = ref.current;
    el?.querySelector("button,input")?.focus();
    const key = (e) => {
      if (e.key === "Escape") onClose();
      if (e.key === "Tab") {
        const f = Array.from(
          el.querySelectorAll('button,a,input,select,textarea,[tabindex="0"]'),
        );
        const first = f[0],
          last = f.at(-1);
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last?.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first?.focus();
        }
      }
    };
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("keydown", key);
      previous?.focus();
    };
  }, []);
  return (
    <div
      className="overlay"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <motion.section
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={"modal " + (wide ? "wide" : "")}
        initial={reduce ? false : { opacity: 0, scale: 0.97 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ type: "spring", stiffness: 380, damping: 32 }}
      >
        <header>
          <h2>{title}</h2>
          <IconButton icon={X} label="Close dialog" onClick={onClose} />
        </header>
        {children}
      </motion.section>
    </div>
  );
}
export function Field({ label, children, ...props }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children || <input {...props} />}
    </label>
  );
}
export function Empty({ title, children }) {
  return (
    <div className="empty">
      <BookOpen size={30} />
      <h3>{title}</h3>
      <p>{children}</p>
    </div>
  );
}
export function FAQ({ items }) {
  return (
    <div className="faq-list">
      {items.map(([q, a]) => (
        <details key={q}>
          <summary>
            {q}
            <ChevronDown size={18} />
          </summary>
          <p>{a}</p>
        </details>
      ))}
    </div>
  );
}
export function SectionTitle({ eyebrow, title, children }) {
  return (
    <div className="section-title">
      {eyebrow && <p className="eyebrow">{eyebrow}</p>}
      <h2>{title}</h2>
      {children && <p>{children}</p>}
    </div>
  );
}
export function download(name, text, type = "text/plain") {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

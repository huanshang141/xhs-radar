import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown } from 'lucide-react'

export interface SelectOption {
  value: string
  label: string
  description?: string
  disabled?: boolean
}

interface SelectProps {
  value: string
  onChange: (value: string) => void
  options: SelectOption[]
  placeholder?: string
  ariaLabel?: string
  id?: string
  size?: 'sm' | 'md'
  className?: string
  disabled?: boolean
}

interface MenuCoords {
  top: number
  left: number
  width: number
  maxHeight: number
  placement: 'bottom' | 'top'
}

const EXIT_DURATION_MS = 110

export function Select({
  value,
  onChange,
  options,
  placeholder,
  ariaLabel,
  id,
  size = 'md',
  className = '',
  disabled = false,
}: SelectProps) {
  const [open, setOpen] = useState(false)
  const [mounted, setMounted] = useState(false)
  const [closing, setClosing] = useState(false)
  const [coords, setCoords] = useState<MenuCoords>({
    top: 0,
    left: 0,
    width: 200,
    maxHeight: 240,
    placement: 'bottom',
  })
  const [activeIndex, setActiveIndex] = useState(-1)
  const triggerRef = useRef<HTMLButtonElement | null>(null)
  const menuRef = useRef<HTMLDivElement | null>(null)
  const closeTimerRef = useRef<number | null>(null)

  const selectedOption = options.find((opt) => opt.value === value)

  const computeCoords = useCallback((): MenuCoords | null => {
    const btn = triggerRef.current
    if (!btn) return null
    const rect = btn.getBoundingClientRect()
    const spaceBelow = window.innerHeight - rect.bottom - 12
    const spaceAbove = rect.top - 12
    const preferredHeight = Math.min(256, Math.max(options.length * 38 + 12, 80))
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - Math.max(rect.width, 160) - 8))

    if (spaceBelow >= 140 || spaceBelow >= spaceAbove) {
      const maxHeight = Math.max(120, Math.min(256, spaceBelow))
      return {
        top: rect.bottom + 6,
        left,
        width: rect.width,
        maxHeight,
        placement: 'bottom',
      }
    }
    const maxHeight = Math.max(120, Math.min(256, spaceAbove))
    const estHeight = Math.min(preferredHeight, maxHeight)
    return {
      top: Math.max(8, rect.top - estHeight - 6),
      left,
      width: rect.width,
      maxHeight,
      placement: 'top',
    }
  }, [options.length])

  const openMenu = useCallback(() => {
    if (disabled) return
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
    const nextCoords = computeCoords()
    if (nextCoords) {
      setCoords(nextCoords)
    }
    const idx = options.findIndex((o) => o.value === value)
    setActiveIndex(idx >= 0 ? idx : 0)
    setClosing(false)
    setMounted(true)
    setOpen(true)
  }, [computeCoords, disabled, options, value])

  const closeMenu = useCallback(() => {
    if (!open && !mounted) return
    setOpen(false)
    setClosing(true)
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current)
    }
    closeTimerRef.current = window.setTimeout(() => {
      setMounted(false)
      setClosing(false)
      closeTimerRef.current = null
    }, EXIT_DURATION_MS)
  }, [mounted, open])

  useEffect(() => {
    return () => {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current)
      }
    }
  }, [])

  useEffect(() => {
    if (!open) return

    const handlePointerDown = (e: PointerEvent) => {
      const target = e.target as Node
      if (triggerRef.current?.contains(target) || menuRef.current?.contains(target)) {
        return
      }
      closeMenu()
    }

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        closeMenu()
        triggerRef.current?.focus()
      } else if (e.key === 'ArrowDown') {
        e.preventDefault()
        setActiveIndex((prev) => {
          const next = prev + 1
          return next >= options.length ? 0 : next
        })
      } else if (e.key === 'ArrowUp') {
        e.preventDefault()
        setActiveIndex((prev) => {
          const next = prev - 1
          return next < 0 ? options.length - 1 : next
        })
      } else if (e.key === 'Enter' && activeIndex >= 0 && options[activeIndex]) {
        e.preventDefault()
        const opt = options[activeIndex]
        if (!opt.disabled) {
          onChange(opt.value)
          closeMenu()
          triggerRef.current?.focus()
        }
      }
    }

    const handleReposition = () => {
      const next = computeCoords()
      if (next) setCoords(next)
    }

    window.addEventListener('pointerdown', handlePointerDown)
    window.addEventListener('keydown', handleKeyDown)
    window.addEventListener('resize', handleReposition)
    window.addEventListener('scroll', handleReposition, true)
    return () => {
      window.removeEventListener('pointerdown', handlePointerDown)
      window.removeEventListener('keydown', handleKeyDown)
      window.removeEventListener('resize', handleReposition)
      window.removeEventListener('scroll', handleReposition, true)
    }
  }, [open, computeCoords, closeMenu, options, activeIndex, onChange])

  const toggleOpen = () => {
    if (disabled) return
    if (open) {
      closeMenu()
    } else {
      openMenu()
    }
  }

  const sizeClass =
    size === 'sm' ? 'px-2.5 py-1.5 text-xs rounded-lg' : 'px-3 py-2 text-sm rounded-lg'

  const animClass = closing
    ? coords.placement === 'bottom'
      ? 'animate-select-out-down'
      : 'animate-select-out-up'
    : coords.placement === 'bottom'
      ? 'animate-select-in-down'
      : 'animate-select-in-up'

  return (
    <>
      <button
        ref={triggerRef}
        id={id}
        type="button"
        disabled={disabled}
        role="combobox"
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-label={ariaLabel}
        onClick={toggleOpen}
        className={`flex items-center justify-between gap-2 border bg-white text-left font-medium text-slate-800 transition ${sizeClass} ${
          open
            ? 'border-[#FF2442] ring-[3px] ring-[#FF2442]/15'
            : 'border-slate-200 hover:border-slate-300'
        } ${disabled ? 'cursor-not-allowed bg-slate-50 text-slate-400' : 'cursor-pointer'} ${className}`}
      >
        <span className={`truncate ${!selectedOption ? 'text-slate-400' : ''}`}>
          {selectedOption ? selectedOption.label : placeholder || ''}
        </span>
        <ChevronDown
          className={`h-4 w-4 shrink-0 text-slate-400 transition-transform duration-150 ${
            open ? 'rotate-180 text-[#FF2442]' : ''
          }`}
        />
      </button>

      {mounted &&
        createPortal(
          <div
            ref={menuRef}
            role="listbox"
            aria-label={ariaLabel}
            style={{
              position: 'fixed',
              top: coords.top,
              left: coords.left,
              minWidth: Math.max(coords.width, 160),
              maxWidth: 'calc(100vw - 16px)',
              maxHeight: coords.maxHeight,
              transformOrigin: coords.placement === 'bottom' ? 'top center' : 'bottom center',
            }}
            className={`z-[70] overflow-y-auto rounded-xl border border-slate-200 bg-white p-1.5 shadow-xl shadow-slate-900/10 ${animClass}`}
          >
            {options.map((opt, idx) => {
              const selected = opt.value === value
              const highlighted = idx === activeIndex
              return (
                <button
                  key={opt.value}
                  type="button"
                  role="option"
                  aria-selected={selected}
                  disabled={opt.disabled}
                  onMouseEnter={() => setActiveIndex(idx)}
                  onClick={() => {
                    if (opt.disabled) return
                    onChange(opt.value)
                    closeMenu()
                    triggerRef.current?.focus()
                  }}
                  className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2.5 text-left text-sm transition-colors sm:py-2 sm:text-xs ${
                    opt.disabled
                      ? 'cursor-not-allowed text-slate-300'
                      : selected
                        ? 'bg-[#FFF1F2] font-semibold text-[#BE123C]'
                        : highlighted
                          ? 'bg-slate-50 text-slate-900'
                          : 'text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  <div className="min-w-0 flex-1">
                    <div className="truncate">{opt.label}</div>
                    {opt.description && (
                      <div className="truncate text-[11px] font-normal text-slate-400">
                        {opt.description}
                      </div>
                    )}
                  </div>
                  {selected && <Check className="h-3.5 w-3.5 shrink-0 text-[#FF2442]" />}
                </button>
              )
            })}
          </div>,
          document.body,
        )}
    </>
  )
}

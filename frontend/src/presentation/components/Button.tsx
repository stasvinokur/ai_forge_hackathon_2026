import type { ComponentPropsWithRef } from 'react'

export type ButtonProps = {
  variant?: 'primary' | 'ghost' | 'outline'
  size?: 'md' | 'lg'
} & (
  | (ComponentPropsWithRef<'button'> & { as?: 'button'; href?: never })
  | (ComponentPropsWithRef<'a'> & { as: 'a'; href: string })
)

const variants = {
  primary: 'border-transparent bg-accent text-accent-ink shadow-[0_6px_22px] shadow-accent/20 hover:bg-accent-hover disabled:shadow-none disabled:hover:bg-accent',
  ghost: 'border-transparent text-text-2 hover:bg-line-soft',
  outline: 'border-line text-text-2 hover:bg-line-soft',
}

const sizes = {
  md: 'min-h-11 min-w-11 rounded-xl px-3.5 text-sm',
  lg: 'min-h-[60px] min-w-[60px] rounded-2xl px-5 text-base',
}

export function Button({ variant = 'primary', size = 'md', className = '', ...element }: ButtonProps) {
  const classes = `inline-flex cursor-pointer items-center justify-center gap-2 border py-2 text-center font-bold disabled:cursor-default disabled:opacity-60 ${variants[variant]} ${sizes[size]} ${className}`

  if (element.as === 'a') {
    const { as: _, ...props } = element
    return <a {...props} className={classes} />
  }

  const { as: _, type = 'button', ...props } = element
  return <button {...props} type={type} className={classes} />
}

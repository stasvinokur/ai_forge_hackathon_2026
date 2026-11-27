export type Role = 'mechanic' | 'chief' | 'admin'

export interface SessionUser {
  login: string
  role: Role
  consentGranted: boolean
}

export type Role = 'mechanic' | 'chief'

export interface SessionUser {
  login: string
  role: Role
  consentGranted: boolean
}

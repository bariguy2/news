import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import SignIn from './SignIn.jsx'
import { authClient } from '../auth.js'

vi.mock('../auth.js', () => ({ authClient: { auth: {
  signUp: vi.fn(), signInWithPassword: vi.fn(), resetPasswordForEmail: vi.fn(), updateUser: vi.fn(),
} } }))

describe('account sign-in', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    authClient.auth.signUp.mockResolvedValue({ data: {}, error: null })
    authClient.auth.resetPasswordForEmail.mockResolvedValue({ error: null })
  })

  it('reports login failures and allows retry without persisting the password', async () => {
    authClient.auth.signInWithPassword.mockResolvedValueOnce({ error: { message: 'Invalid login credentials' } })
    render(<SignIn />)
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'reader@example.com' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'a private password' } })
    await act(async () => fireEvent.submit(screen.getByRole('button', { name: 'Sign in' }).closest('form')))
    expect(screen.getByRole('alert')).toHaveTextContent('Invalid login credentials')
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeEnabled()
    expect(authClient.auth.signInWithPassword).toHaveBeenCalledWith({
      email: 'reader@example.com', password: 'a private password',
    })
  })

  it('explains email confirmation and sends password recovery to the app callback', async () => {
    render(<SignIn />)
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'reader@example.com' } })
    const password = screen.getByLabelText('Password')
    expect(password).toHaveAccessibleDescription('Use at least 12 characters.')
    fireEvent.change(password, { target: { value: 'a private password' } })
    await act(async () => fireEvent.submit(screen.getByRole('button', { name: 'Create account' }).closest('form')))
    expect(screen.getByRole('status')).toHaveTextContent('Check your email')
    expect(screen.getByLabelText('Password')).toHaveValue('')
    fireEvent.click(screen.getByRole('button', { name: 'Back to sign in' }))
    fireEvent.click(screen.getByRole('button', { name: 'Forgot password?' }))
    await act(async () => fireEvent.submit(screen.getByRole('button', { name: 'Reset password' }).closest('form')))
    expect(authClient.auth.resetPasswordForEmail).toHaveBeenCalledWith('reader@example.com', {
      redirectTo: window.location.origin + '/reset-password',
    })
    expect(screen.getByRole('status')).toHaveTextContent('If this email')
  })
})

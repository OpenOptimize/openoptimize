export type ErrorCode = 'no_title' | 'missing_uploads' | 'bad_request'

/** A draft or request that can't be rendered, for a reason the caller can act on. */
export class RenderError extends Error {
  readonly code: ErrorCode
  readonly uploads: string[] | undefined

  constructor(code: ErrorCode, message: string, uploads?: string[]) {
    super(message)
    this.code = code
    this.uploads = uploads
  }
}

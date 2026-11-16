// duix-guiji-light ships an untyped UMD bundle; declare the surface we use.
declare module 'duix-guiji-light' {
  export interface DuixStartOptions {
    muted?: boolean
    openAsr?: boolean
    wipeGreen?: boolean
    userId?: number
    vadSilenceTime?: number
    enableLLM?: number
  }

  export interface DuixSpeakOptions {
    content: string
    audio?: string
    interrupt?: boolean
  }

  export interface DuixInitOptions {
    sign: string
    containerLable: string
    conversationId: string
    platform: string
  }

  export interface DuixStartResult {
    err?: unknown
    data?: Record<string, unknown>
  }

  export default class DUIX {
    init(options: DuixInitOptions): Promise<unknown>
    start(options?: DuixStartOptions): Promise<DuixStartResult>
    speak(options: DuixSpeakOptions): Promise<unknown>
    break(): void
    stop(): void
    resume(): void
    setVideoMuted(flag: boolean): void
    openAsr(): void
    closeAsr(): void
    startRecord(): Promise<unknown>
    stopRecord(): Promise<unknown>
    getLocalStream(): MediaStream | null
    getRemoteStream(): MediaStream | null
    on(event: string, callback: (data?: unknown) => void): void
  }
}

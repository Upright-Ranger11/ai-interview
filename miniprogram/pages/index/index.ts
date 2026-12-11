// index.ts
const BASE_URL = 'http://127.0.0.1:8765'
const ROLE_CARD_NAME = '技术面试官'

const ROLE_NAME = '面试官 A'
const ROLE_TITLE = '技术面试官 A · C 语言底层开发初面'
const ROLE_DESC = '简短友好 · 一次一问 · 协作 L3/L4 追问'
const ROLE_INITIAL = 'A'
const COACH_TITLE = '面试教练 · 复盘框架'
const COACH_DESC = '只分析不评判 · 低分先行 · 引用原话'
const COACH_INITIAL = '教'
const COACH_LOG_KEY = 'coachLogs'
const SESSION_STORAGE_KEY = 'last_sessionId'
const MESSAGE_SNAPSHOT_KEY = 'message_snapshot'

type ActiveRole = 'interviewer' | 'coach'

interface Message {
  id: number
  msgId: string
  role: 'ai' | 'user' | 'system'
  text: string
  roundLabel?: string
  senderLabel?: string
  roleClass?: string
  checkLabel?: string
  checkClass?: string
}

interface RoundLink {
  label: string
  msgId: string
}

interface MessageSnapshot {
  sessionId: string
  messages: Message[]
  roundLinks: RoundLink[]
  checkContexts: Record<number, CheckContext>
  nextMessageId: number
  result: FeedbackResult | null
  status: 'ongoing' | 'finished'
  sessionStatus: string
  currentRole: string
  currentRound: string
  updatedAt: number
}

interface FeedbackResult {
  score: number
  feedback: string
}

interface CheckContext {
  userMsg: string
  expectedText: string
}

interface CoachLog {
  id: number
  time: string
  score: number
  lowCount: number
  highCount: number
}

interface CoachAnalysis {
  askedQuestions: string[]
  feedback: string
  lowItems: string[]
  highItems: string[]
  logs: CoachLog[]
  trend: string
}

function postJson<T>(path: string, data: Record<string, any>): Promise<T> {
  return new Promise((resolve, reject) => {
    wx.request({
      url: `${BASE_URL}${path}`,
      method: 'POST',
      data,
      header: { 'content-type': 'application/json' },
      dataType: 'json',
      success: (res) => {
        const body = res.data as any
        if (res.statusCode >= 200 && res.statusCode < 300 && body && typeof body.code !== 'number') {
          resolve(body as T)
          return
        }
        const msg = body && typeof body.msg === 'string' ? body.msg : `请求失败（${res.statusCode}）`
        reject(new Error(msg))
      },
      fail: () => reject(new Error('网络请求失败，请检查后端地址或域名配置')),
    })
  })
}

function formatCurrentRound(value: any): string {
  if (typeof value === 'string' && value.trim()) {
    return value.trim()
  }
  if (typeof value === 'number') {
    return `第 ${value} 轮`
  }
  if (value && typeof value === 'object') {
    const current = value.current ?? value.round ?? value.x ?? value.now ?? ''
    const total = value.total ?? value.y ?? value.count ?? value.max ?? ''
    if (current !== '' && total !== '') {
      return `第 ${current} 轮，共 ${total} 轮`
    }
    if (current !== '') {
      return `第 ${current} 轮`
    }
  }
  return '轮次待返回'
}

function formatSenderRole(value: any): string {
  if (typeof value !== 'string' || !value.trim()) {
    return '技术面试官'
  }
  const text = value.trim()
  if (/HR|hr|人力|人事|面试官B|面试官 B/i.test(text)) {
    return 'HR'
  }
  if (/复盘|教练/.test(text)) {
    return '复盘教练'
  }
  if (/用户|候选人|我/.test(text)) {
    return '用户'
  }
  return '技术面试官'
}

function formatRoleClass(role: string): string {
  if (role === '用户') {
    return 'role-user'
  }
  if (role === 'HR') {
    return 'role-hr'
  }
  if (role === '复盘教练') {
    return 'role-coach'
  }
  return 'role-interviewer'
}

function normalizeSessionStatus(value: any): { status: 'ongoing' | 'finished'; text: string } | null {
  if (value === undefined || value === null || value === '') {
    return null
  }
  const text = String(value)
  const finished =
    text === 'finished' || text === 'completed' || text === '已结束' || text === '已完成'
  return {
    status: finished ? 'finished' : 'ongoing',
    text: finished ? '已结束' : '进行中',
  }
}

function splitFeedback(feedback: string): string[] {
  return feedback
    .split(/[\n\r]+|[。！？!?；;]/)
    .map((item) => item.trim())
    .filter((item) => item.length > 0)
}

function formatLogTime(timestamp: number): string {
  const date = new Date(timestamp)
  const pad = (value: number) => (value < 10 ? `0${value}` : `${value}`)
  return `${date.getMonth() + 1}月${date.getDate()}日 ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function buildCoachAnalysis(result: FeedbackResult | null, logs: CoachLog[], userMessages: string[]): CoachAnalysis {
  if (!result) {
    const latest = logs[0]
    const trend = latest
      ? `最近一次训练为 ${latest.score} 分，完成新面试后可继续对比变化。`
      : '这是第一次复盘记录，后续可以对比每次训练的变化。'
    return { askedQuestions: userMessages, feedback: '', lowItems: [], highItems: [], logs, trend }
  }

  const lines = splitFeedback(result.feedback)
  const lowItems = lines.filter((line) => /不足|薄弱|欠缺|建议|改进|需要|问题|不够|未/.test(line))
  const highItems = lines.filter((line) => /亮点|优势|较好|优秀|清楚|充分|掌握|准确|表现好/.test(line))
  const current = logs[0]
  const previous = logs[1]
  const trend = previous
    ? `相比上次训练 ${previous.score} 分，本次${
        current && current.score > previous.score ? '提升' : current && current.score < previous.score ? '回落' : '持平'
      } ${current ? Math.abs(current.score - previous.score) : 0} 分。`
    : '这是第一次复盘记录，后续可以对比每次训练的变化。'

  return {
    askedQuestions: userMessages,
    feedback: result.feedback,
    lowItems,
    highItems,
    logs,
    trend,
  }
}

function getComposerMeta(canSubmit: boolean) {
  if (!canSubmit) {
    return {
      inputPlaceholder: '面试已结束，如需继续练习请重新开始',
      submitLabel: '已结束',
      composerTip: '可查看反馈报告',
    }
  }
  return {
    inputPlaceholder: '请输入你的回答…',
    submitLabel: '提交回答',
    composerTip: '回答由后端面试官继续追问',
  }
}

Component({
  options: {
    multipleSlots: true,
  },
  data: {
    status: 'ongoing' as 'ongoing' | 'finished',
    sessionStatus: '进行中',
    currentRole: '连接中',
    currentRound: '轮次待返回',
    activeRole: 'interviewer' as ActiveRole,
    roleName: ROLE_NAME,
    roleTitle: ROLE_TITLE,
    roleDesc: ROLE_DESC,
    roleInitial: ROLE_INITIAL,
    sessionId: '',
    busy: false,
    answer: '',
    canSubmit: true,
    ...getComposerMeta(true),
    messages: [] as Message[],
    roundLinks: [] as RoundLink[],
    result: null as FeedbackResult | null,
    feedbackOpen: false,
    recordOpen: false,
    resumeOnSwitch: false,
    nextMessageId: 1,
    scrollToView: '',
    checkContexts: {} as Record<number, CheckContext>,
    coachTitle: COACH_TITLE,
    coachDesc: COACH_DESC,
    coachInitial: COACH_INITIAL,
    coachAnalysis: null as CoachAnalysis | null,
    coachLogs: [] as CoachLog[],
  },
  lifetimes: {
    attached() {
      const logs = (wx.getStorageSync(COACH_LOG_KEY) || []) as CoachLog[]
      this.setData({ coachLogs: logs })
      if (!this.restoreFromCache()) {
        this.initInterview()
      } else {
        this.resumeInterviewPrompt()
      }
    },
  },
  methods: {
    clearSessionCache() {
      wx.removeStorageSync(SESSION_STORAGE_KEY)
      wx.removeStorageSync(MESSAGE_SNAPSHOT_KEY)
    },
    saveSessionId() {
      if (this.data.sessionId) {
        wx.setStorageSync(SESSION_STORAGE_KEY, this.data.sessionId)
      }
    },
    saveSnapshot() {
      if (!this.data.sessionId) {
        return
      }
      wx.setStorageSync(SESSION_STORAGE_KEY, this.data.sessionId)
      const snapshot: MessageSnapshot = {
        sessionId: this.data.sessionId,
        messages: this.data.messages,
        roundLinks: this.data.roundLinks,
        checkContexts: this.data.checkContexts,
        nextMessageId: this.data.nextMessageId,
        result: this.data.result,
        status: this.data.status,
        sessionStatus: this.data.sessionStatus,
        currentRole: this.data.currentRole,
        currentRound: this.data.currentRound,
        updatedAt: Date.now(),
      }
      wx.setStorageSync(MESSAGE_SNAPSHOT_KEY, snapshot)
    },
    restoreFromCache(): boolean {
      const sessionId = wx.getStorageSync(SESSION_STORAGE_KEY)
      const snapshot = wx.getStorageSync(MESSAGE_SNAPSHOT_KEY) as MessageSnapshot | null
      if (!sessionId || !snapshot || !Array.isArray(snapshot.messages) || snapshot.sessionId !== sessionId) {
        return false
      }
      const status = snapshot.status === 'finished' ? 'finished' : 'ongoing'
      const canSubmit = status === 'ongoing'
      const nextMessageId =
        snapshot.nextMessageId || snapshot.messages.reduce((max, item) => Math.max(max, item.id), 0) + 1
      this.setData({
        sessionId,
        status,
        sessionStatus: snapshot.sessionStatus || (status === 'finished' ? '已结束' : '进行中'),
        currentRole: snapshot.currentRole || '连接中',
        currentRound: snapshot.currentRound || '轮次待返回',
        messages: snapshot.messages,
        roundLinks: snapshot.roundLinks || [],
        checkContexts: snapshot.checkContexts || {},
        nextMessageId,
        result: snapshot.result || null,
        activeRole: 'interviewer',
        feedbackOpen: false,
        recordOpen: false,
        resumeOnSwitch: false,
        busy: false,
        answer: '',
        canSubmit,
        ...getComposerMeta(canSubmit),
        scrollToView: '',
      })
      return true
    },
    showError(error: any) {
      const message = error instanceof Error ? error.message : '请求失败'
      wx.showToast({ title: message, icon: 'none' })
    },
    applyBackendState(body: any) {
      const patch: Record<string, any> = {}
      if (typeof body.current_role === 'string' && body.current_role.trim()) {
        patch.currentRole = formatSenderRole(body.current_role)
      }
      if (body.current_round !== undefined) {
        patch.currentRound = formatCurrentRound(body.current_round)
      }
      const status = normalizeSessionStatus(body.status ?? body.session_status ?? body.状态)
      if (status) {
        patch.status = status.status
        patch.sessionStatus = status.text
      }
      if (Object.keys(patch).length > 0) {
        this.setData(patch)
      }
    },
    switchRole(e: any) {
      const role = e.currentTarget.dataset.role as ActiveRole
      const shouldResume = role === 'interviewer' && this.data.resumeOnSwitch
      if (role === 'coach') {
        this.buildCoachView()
      }
      this.setData({ activeRole: role, recordOpen: false, resumeOnSwitch: false })
      if (shouldResume) {
        this.resumeInterviewPrompt()
      }
    },
    buildCoachView() {
      const logs = (wx.getStorageSync(COACH_LOG_KEY) || []) as CoachLog[]
      const userMessages = this.data.messages
        .filter((item) => item.role === 'user')
        .map((item) => item.text)
      const coachAnalysis = buildCoachAnalysis(this.data.result, logs, userMessages)
      this.setData({ coachLogs: logs, coachAnalysis })
    },
    initInterview() {
      this.clearSessionCache()
      this.setData({
        status: 'ongoing',
        sessionStatus: '进行中',
        currentRole: '连接中',
        currentRound: '轮次待返回',
        sessionId: '',
        busy: true,
        answer: '',
        canSubmit: true,
        ...getComposerMeta(true),
        messages: [],
        roundLinks: [],
        result: null,
        feedbackOpen: false,
        recordOpen: false,
        resumeOnSwitch: false,
        nextMessageId: 1,
        scrollToView: '',
        checkContexts: {},
      })
      this.createSession()
    },
    createSession() {
      postJson<{ session_id: string }>('/interviews', { role_card_name: ROLE_CARD_NAME })
        .then((res) => {
          this.applyBackendState(res)
          if (!res.session_id) {
            throw new Error('后端未返回 session_id')
          }
          this.setData({ sessionId: res.session_id })
          this.saveSessionId()
          return postJson<{ ai_reply: string }>('/chat', {
            session_id: res.session_id,
            user_msg: '开始面试',
          })
        })
        .then((res) => {
          this.applyBackendState(res)
          const reply = res.ai_reply || '面试已开始，请回答第一个问题。'
          this.addAiMessage(reply, { userMsg: '开始面试', expectedText: reply }, res)
          this.setData({ busy: false })
        })
        .catch((error) => {
          this.setData({ busy: false })
          this.showError(error)
        })
    },
    resumeInterviewPrompt() {
      if (this.data.status !== 'ongoing' || !this.data.sessionId) {
        return
      }
      this.setData({ busy: true })
      postJson<{ ai_reply: string }>('/chat', {
        session_id: this.data.sessionId,
        user_msg: '继续面试',
      })
        .then((res) => {
          this.applyBackendState(res)
          const reply = res.ai_reply || ''
          if (reply) {
            this.addAiMessage(reply, { userMsg: '继续面试', expectedText: reply }, res)
          }
        })
        .catch((error) => {
          this.showError(error)
        })
        .finally(() => {
          this.setData({ busy: false })
        })
    },
    createMsgId(id: number): string {
      return `m_${this.data.sessionId || 'local'}_${id}`
    },
    addRoundLink(label: string, msgId: string) {
      if (!label || label === '轮次待返回' || !msgId) {
        return
      }
      if (this.data.roundLinks.some((item) => item.label === label)) {
        return
      }
      this.setData({ roundLinks: this.data.roundLinks.concat({ label, msgId }) })
    },
    jumpToMessage(e: any) {
      const msgId = String(e.currentTarget.dataset.msgId || '')
      if (!msgId) {
        return
      }
      this.setData(
        {
          feedbackOpen: false,
          recordOpen: false,
          activeRole: 'interviewer',
          scrollToView: '',
        },
        () => {
          setTimeout(() => {
            this.setData({ scrollToView: `msg-${msgId}` })
          }, 50)
        },
      )
    },
    addAiMessage(text: string, context: CheckContext, body?: any) {
      const id = this.data.nextMessageId
      const backendMsgId = body && (body.msg_id || body.ai_msg_id || body.message_id)
      const msgId = backendMsgId ? String(backendMsgId) : this.createMsgId(id)
      const senderLabel = body ? formatSenderRole(body.current_role) : this.data.currentRole
      const message: Message = {
        id,
        msgId,
        role: 'ai',
        text,
        roundLabel: body && body.current_round !== undefined ? formatCurrentRound(body.current_round) : this.data.currentRound,
        senderLabel,
        roleClass: formatRoleClass(senderLabel),
      }
      const messages = this.data.messages.concat(message)
      const checkContexts = { ...this.data.checkContexts, [id]: context }
      this.setData(
        {
          messages,
          checkContexts,
          nextMessageId: id + 1,
          scrollToView: `msg-${msgId}`,
        },
        () => this.saveSnapshot(),
      )
    },
    addSystemMessage(text: string, body?: any) {
      const id = this.data.nextMessageId
      const backendMsgId = body && (body.msg_id || body.system_msg_id || body.message_id)
      const msgId = backendMsgId ? String(backendMsgId) : this.createMsgId(id)
      const senderLabel = body ? formatSenderRole(body.current_role) : this.data.currentRole
      const message: Message = {
        id,
        msgId,
        role: 'system',
        text,
        roundLabel: body && body.current_round !== undefined ? formatCurrentRound(body.current_round) : this.data.currentRound,
        senderLabel,
        roleClass: formatRoleClass(senderLabel),
      }
      this.setData(
        {
          messages: this.data.messages.concat(message),
          nextMessageId: id + 1,
          scrollToView: `msg-${msgId}`,
        },
        () => this.saveSnapshot(),
      )
    },
    openRecords() {
      this.setData({ recordOpen: true })
    },
    closeRecords() {
      this.setData({ recordOpen: false })
    },
    onAnswerInput(e: any) {
      this.setData({ answer: e.detail.value || '' })
    },
    requestHint() {
      if (!this.data.canSubmit || this.data.busy) {
        return
      }
      this.sendUserMessage('提示')
    },
    sendUserMessage(text: string, restoreText = '') {
      if (!this.data.canSubmit || this.data.busy) {
        return
      }
      if (!this.data.sessionId) {
        wx.showToast({ title: '会话尚未就绪', icon: 'none' })
        return
      }

      this.setData({ answer: '', busy: true })
      postJson<{ ai_reply: string }>('/chat', {
        session_id: this.data.sessionId,
        user_msg: text,
      })
        .then((res) => {
          this.applyBackendState(res)
          const reply = res.ai_reply || ''
          const userId = this.data.nextMessageId
          const backendUserMsgId = res.user_msg_id || res.user_message_id
          const userMsgId = backendUserMsgId ? String(backendUserMsgId) : this.createMsgId(userId)
          this.setData({
            messages: this.data.messages.concat({
              id: userId,
              msgId: userMsgId,
              role: 'user',
              text,
              roundLabel: this.data.currentRound,
              senderLabel: '用户',
              roleClass: 'role-user',
            }),
            nextMessageId: userId + 1,
          })
          this.addRoundLink(this.data.currentRound, userMsgId)
          this.addAiMessage(reply, { userMsg: text, expectedText: reply }, res)
        })
        .catch((error) => {
          this.setData({ answer: restoreText })
          this.showError(error)
        })
        .finally(() => {
          this.setData({ busy: false })
        })
    },
    submitAnswer() {
      if (!this.data.canSubmit || this.data.busy) {
        return
      }
      const text = this.data.answer.trim()
      if (!text) {
        wx.showToast({ title: '请输入回答内容', icon: 'none' })
        return
      }
      this.sendUserMessage(text, text)
    },
    runCheck(e: any) {
      const id = Number(e.currentTarget.dataset.id)
      const index = this.data.messages.findIndex((item) => item.id === id)
      if (index === -1) {
        return
      }
      const message = this.data.messages[index]
      const context = this.data.checkContexts[id]
      let passed = false

      if (context && message.text === context.expectedText) {
        const previous = this.data.messages[index - 1]
        passed = context.userMsg === '开始面试' ||
          context.userMsg === '继续面试' ||
          (!!previous && previous.role === 'user' && previous.text === context.userMsg)
      }

      this.setData(
        {
          [`messages[${index}].checkLabel`]: passed ? '✓' : '×',
          [`messages[${index}].checkClass`]: passed ? 'pass' : 'fail',
        },
        () => this.saveSnapshot(),
      )
    },
    exitInterview() {
      if (this.data.status === 'finished' || this.data.busy) {
        return
      }
      wx.showModal({
        title: '退出面试',
        content: '退出后不会结束本次面试，下次进入可从当前阶段继续。确定退出吗？',
        confirmText: '退出',
        cancelText: '继续面试',
        success: (res) => {
          if (!res.confirm) {
            return
          }
          this.buildCoachView()
          this.setData(
            {
              activeRole: 'coach',
              answer: '',
              feedbackOpen: false,
              recordOpen: false,
              resumeOnSwitch: true,
            },
            () => this.saveSnapshot(),
          )
          wx.showToast({ title: '已退出，返回面试可继续', icon: 'none' })
        },
      })
    },
    endInterviewNow() {
      this.finishInterview(true)
    },
    endInterview() {
      if (this.data.status === 'finished') {
        if (!this.data.result && this.data.sessionId) {
          this.finishInterview()
          return
        }
        this.setData({ feedbackOpen: true })
        return
      }
      if (this.data.busy) {
        wx.showModal({
          title: '结束面试',
          content: '当前正在等待面试官回复，仍要结束面试并生成反馈吗？',
          confirmText: '强制结束',
          cancelText: '继续等待',
          success: (res) => {
            if (res.confirm) {
              this.setData({ busy: false })
              this.finishInterview(true)
            }
          },
        })
        return
      }
      wx.showModal({
        title: '结束面试',
        content: '结束后将向后端请求总分和复盘反馈。确定结束吗？',
        confirmText: '结束并查看',
        cancelText: '继续面试',
        success: (res) => {
          if (res.confirm) {
            this.finishInterview(true)
          }
        },
      })
    },
    finishInterview(force = false) {
      if (!this.data.sessionId) {
        wx.showToast({ title: '会话尚未就绪', icon: 'none' })
        return
      }
      if (this.data.busy && !force) {
        wx.showToast({ title: '请等待当前请求完成后再结束', icon: 'none' })
        return
      }
      this.setData({ busy: true })
      wx.showLoading({ title: '正在生成反馈', mask: true })
      postJson<{ score: number; feedback: string }>('/finish', { session_id: this.data.sessionId })
        .then((res) => {
          this.applyBackendState(res)
          const result: FeedbackResult = {
            score: Number(res.score) || 0,
            feedback: typeof res.feedback === 'string' ? res.feedback : '',
          }
          const now = Date.now()
          const lines = splitFeedback(result.feedback)
          const log: CoachLog = {
            id: now,
            time: formatLogTime(now),
            score: result.score,
            lowCount: lines.filter((line) => /不足|薄弱|欠缺|建议|改进|需要|问题|不够|未/.test(line)).length,
            highCount: lines.filter((line) => /亮点|优势|较好|优秀|清楚|充分|掌握|准确|表现好/.test(line)).length,
          }
          const storedLogs = (wx.getStorageSync(COACH_LOG_KEY) || []) as CoachLog[]
          const coachLogs = [log, ...storedLogs].slice(0, 10)
          wx.setStorageSync(COACH_LOG_KEY, coachLogs)

          const userMessages = this.data.messages
            .filter((item) => item.role === 'user')
            .map((item) => item.text)
          const coachAnalysis = buildCoachAnalysis(result, coachLogs, userMessages)

          this.addSystemMessage(`面试已结束，后端综合得分 ${result.score} 分。复盘反馈已生成。`, res)

          this.setData(
            {
              result,
              status: 'finished',
              sessionStatus: '已结束',
              canSubmit: false,
              ...getComposerMeta(false),
              feedbackOpen: true,
              coachLogs,
              coachAnalysis,
            },
            () => this.saveSnapshot(),
          )
        })
        .catch((error) => {
          this.showError(error)
        })
        .finally(() => {
          wx.hideLoading()
          this.setData({ busy: false })
        })
    },
    viewFeedback() {
      if (!this.data.result) {
        if (!this.data.sessionId) {
          wx.showToast({ title: '请先开始面试', icon: 'none' })
          return
        }
        this.finishInterview()
        return
      }
      this.setData({ feedbackOpen: true })
    },
    closeFeedback() {
      this.setData({ feedbackOpen: false })
    },
    restartInterview() {
      this.initInterview()
    },
    noop() {},
  },
})

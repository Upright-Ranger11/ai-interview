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
  version?: number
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

interface CoachFocus {
  首要练习?: { 维度: string; 轮次: number; 原题: string; 建议: string }
  值得保留?: { 维度: string; 轮次: number; 原话: string; 做法: string } | null
  旧报告回顾?: boolean
}

interface FeedbackResult {
  practice?: { dimension: string; round: number; question: string; advice: string }
  strength?: { dimension: string; round: number; quote: string; action: string }
  fromArchive?: boolean
  technical?: number
  minutes?: string
  partial?: boolean
  score: number | null
  feedback: string
}

interface CheckContext {
  userMsg: string
  expectedText: string
}

interface CoachLog {
  sessionId?: string
  id: number
  time: string
  score: number
}

interface CoachAnalysis {
  askedQuestions: string[]
  feedback: string
  logs: CoachLog[]
  trend: string
}

interface ApiReply {
  conflict?: boolean
  session_id: string
  current_role?: string
  current_round?: string
  ai_reply?: string
  user_msg_id?: string
  user_message_id?: string
  status: 'ongoing' | 'finished'
  session_status: string
  score: number | null
  feedback: string
  version: number
  messages: { role: 'ai' | 'user'; text: string; speaker?: string; round?: number | null; label?: string }[]
  record?: {
    反馈: (CoachFocus & { 总分: number }) | null
    问答: { 轮次: number; 回答: string }[]
    交接纪要: { 来源: string; 主题: Record<string, { 证据轮次: number; 要点: string; 待确认: string }> }[]
  }
}

function postJson(path: string, data: Record<string, any>): Promise<ApiReply> {
  return new Promise((resolve, reject) => {
    wx.request({
      url: `${BASE_URL}${path}`,
      method: 'POST',
      data,
      header: { 'content-type': 'application/json' },
      dataType: 'json',
      timeout: 200000,
      success: (res) => {
        const body = res.data as any
        if (body && ((res.statusCode >= 200 && res.statusCode < 300) || (res.statusCode === 409 && body.record))) {
          resolve({ ...body, conflict: res.statusCode === 409 } as ApiReply)
          return
        }
        const msg = (body && (body.error || body.msg)) || `请求失败（${res.statusCode}）`
        reject(new Error(msg))
      },
      fail: (error) => {
        const detail = error.errMsg || ''
        if (/timeout|超时/i.test(detail)) {
          reject(new Error('请求超时。请点“重新连接”核对当前轮次后再提交。'))
        } else if (/domain list|合法域名/i.test(detail)) {
          reject(new Error('请求域名未通过校验。请检查开发者工具的本地调试设置或后端域名配置。'))
        } else if (/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(BASE_URL)) {
          reject(new Error(`无法连接本地面试服务 ${BASE_URL}。在项目根目录打开 PowerShell，运行以下命令，保留窗口后点“重新连接”。\n.\\.venv\\Scripts\\python.exe .\\server.py`))
        } else {
          reject(new Error(`无法连接面试服务 ${BASE_URL}。请检查服务地址与网络后重新连接。`))
        }
      },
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

function formatLogTime(timestamp: number): string {
  const date = new Date(timestamp)
  const pad = (value: number) => (value < 10 ? `0${value}` : `${value}`)
  return `${date.getMonth() + 1}月${date.getDate()}日 ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function storedScore(result: FeedbackResult): number | null {
  if (result.partial || /^(本次使用本地规则反馈|本次面试还没有有效回答)/.test(result.feedback)) return null
  return typeof result.score === 'number' ? result.score : null
}

function buildCoachAnalysis(result: FeedbackResult | null, logs: CoachLog[], userMessages: string[]): CoachAnalysis {
  const verified = logs.filter(log => !!log.sessionId)
  if (!result || result.score === null) {
    const latest = verified[0]
    const trend = result ? '本场未评分，已保存问答。' : latest
      ? `最近一次训练为 ${latest.score} 分，完成新面试后可继续对比变化。`
      : '这是第一次复盘记录，后续可以对比每次训练的变化。'
    return { askedQuestions: userMessages, feedback: result ? result.feedback : '', logs, trend }
  }

  const current = verified[0]
  const previous = verified[1]
  const trend = previous
    ? `相比上次训练 ${previous.score} 分，本次${
        current && current.score > previous.score ? '提升' : current && current.score < previous.score ? '回落' : '持平'
      } ${current ? Math.abs(current.score - previous.score) : 0} 分。`
    : '这是第一次复盘记录，后续可以对比每次训练的变化。'

  return {
    askedQuestions: userMessages,
    feedback: result.feedback,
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
    version: -1,
    connectionError: '',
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
        const saved = wx.getStorageSync(SESSION_STORAGE_KEY) || wx.getStorageSync('technical-interview-session')
        if (saved) {
          this.setData({ sessionId: saved })
          this.resumeInterviewPrompt()
        } else {
          this.initInterview()
        }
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
    saveSnapshot() {
      if (!this.data.sessionId) {
        return
      }
      wx.setStorageSync(SESSION_STORAGE_KEY, this.data.sessionId)
      const snapshot: MessageSnapshot = {
        sessionId: this.data.sessionId,
        version: this.data.version,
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
      let messages = snapshot.messages
      let links = snapshot.roundLinks || []
      let result = snapshot.result
      if (result) {
        result = { ...result, score: storedScore(result) }
        if (result.score === null && !result.partial) {
          result.feedback = '未评分。已保存逐轮问答，可在聊天记录中回看。'
        }
      }
      if ((snapshot.version ?? -1) < 0) {
        // 旧页面把下一题的轮次写到了上一条回答。用回答前的面试官消息恢复定位。
        let questionLabel = ''
        links = []
        messages = messages.map(item => {
          if (item.role === 'ai') questionLabel = item.roundLabel || ''
          if (item.role === 'system' && result && result.score === null &&
              item.text.startsWith('面试已结束，后端综合得分')) {
            return { ...item, text: '面试已结束，本场未评分。' }
          }
          if (item.role !== 'user' || !questionLabel) return item
          if (/^第\s*\d+\s*轮/.test(questionLabel) && item.text !== '提示' &&
              !links.some(link => link.label === questionLabel)) {
            links.push({ label: questionLabel, msgId: item.msgId })
          }
          return { ...item, roundLabel: questionLabel }
        })
      }
      this.setData({
        sessionId,
        version: snapshot.version ?? -1,
        status,
        sessionStatus: snapshot.sessionStatus || (status === 'finished' ? '已结束' : '进行中'),
        currentRole: snapshot.currentRole || '连接中',
        currentRound: snapshot.currentRound || '轮次待返回',
        messages,
        roundLinks: links,
        checkContexts: snapshot.checkContexts || {},
        nextMessageId,
        result: result || null,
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
    showJointSession(body: ApiReply) {
      const record = body.record
      if (!record) return
      const previousId = this.data.sessionId
      const previous = this.data.messages
      let nextRound = 1
      let label = '第 1 轮'
      const links: RoundLink[] = []
      const contexts: Record<number, CheckContext> = {}
      const messages = body.messages.map((item, index): Message => {
        const id = index + 1
        const msgId = 'm_' + body.session_id + '_' + id
        let messageLabel = item.label || label
        if (item.role === 'user') {
          const turn = record.问答[nextRound - 1]
          const round = item.round === undefined && turn && turn.回答 === item.text ? nextRound : item.round
          if (round) {
            messageLabel = formatCurrentRound(round)
            links.push({ label: messageLabel, msgId })
            nextRound = round + 1
          }
        } else {
          const match = /(?:^|\n)第 (\d+) 轮[：:]/.exec(item.text)
          if (match) messageLabel = formatCurrentRound(Number(match[1]))
          label = messageLabel
          const before = body.messages[index - 1]
          contexts[id] = { userMsg: before && before.role === 'user' ? before.text : '开始面试', expectedText: item.text }
        }
        const senderLabel = item.role === 'user' ? '用户' : formatSenderRole(item.speaker)
        const cached = previousId === body.session_id && previous[index]
        return { id, msgId, text: item.text, role: item.role, roundLabel: messageLabel, senderLabel,
          roleClass: formatRoleClass(senderLabel), checkLabel: cached && cached.checkLabel || '',
          checkClass: cached && cached.checkClass || '' }
      })
      const finished = body.status === 'finished'
      const report = record.反馈
      const minutes = (record.交接纪要 || []).map(note => [note.来源, ...Object.keys(note.主题).map(name => {
        const topic = note.主题[name]
        return name + ' · 第 ' + topic.证据轮次 + ' 轮：' + topic.要点 + (topic.待确认 ? '（待确认：' + topic.待确认 + '）' : '')
      })].join('\n')).join('\n\n')
      const practice = report?.首要练习
      const strength = report?.值得保留
      const result = finished ? { score: body.score ?? null, technical: report ? report.总分 : undefined,
        feedback: body.feedback, partial: !report, minutes, fromArchive: report?.旧报告回顾,
        practice: practice && { dimension: practice.维度, round: practice.轮次, question: practice.原题, advice: practice.建议 },
        strength: strength ? { dimension: strength.维度, round: strength.轮次, quote: strength.原话, action: strength.做法 } : undefined } : null
      const logs = (wx.getStorageSync(COACH_LOG_KEY) || []) as CoachLog[]
      if (report && result && result.score !== null && !logs.some(row => row.sessionId === body.session_id)) {
        const now = Date.now()
        logs.unshift({ sessionId: body.session_id, id: now, time: formatLogTime(now), score: result.score })
        logs.splice(10)
        wx.setStorageSync(COACH_LOG_KEY, logs)
      }
      const currentRole = formatSenderRole(body.current_role)
      this.setData({
        sessionId: body.session_id, version: body.version, status: body.status, sessionStatus: body.session_status,
        currentRole, currentRound: formatCurrentRound(body.current_round), messages, roundLinks: links,
        checkContexts: contexts, nextMessageId: messages.length + 1, result, coachLogs: logs, connectionError: '',
        coachAnalysis: buildCoachAnalysis(result, logs, record.问答.map(t => t.回答)),
        feedbackOpen: finished, canSubmit: !finished, ...getComposerMeta(!finished),
        scrollToView: messages.length ? 'msg-' + messages[messages.length - 1].msgId : '',
      }, () => this.saveSnapshot())
    },
    retryConnection() {
      if (this.data.busy) return
      if (this.data.sessionId) this.resumeInterviewPrompt()
      else this.initInterview()
    },
    showError(error: any) {
      const message = error instanceof Error ? error.message : '请求失败'
      this.setData({ connectionError: message })
      if (message.length <= 20) wx.showToast({ title: message, icon: 'none' })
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
        version: -1,
        connectionError: '',
        activeRole: 'interviewer',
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
      postJson('/interviews', { role_card_name: ROLE_CARD_NAME })
        .then(res => {
          if (!res.record) throw new Error('当前连接的是旧版服务，请重启联合面试后端。')
          this.showJointSession(res)
        })
        .catch(error => this.showError(error))
        .finally(() => this.setData({ busy: false }))
    },
    resumeInterviewPrompt() {
      const needsFocus = this.data.version >= 0 && this.data.result?.score != null && !this.data.result.practice
      if (!this.data.sessionId || (this.data.status !== 'ongoing' && !needsFocus)) return
      this.setData({ busy: true, connectionError: '' })
      postJson('/chat', {
        session_id: this.data.sessionId,
        user_msg: '继续面试',
      })
        .then((res) => {
          if (res.record) {
            this.showJointSession(res)
            return
          }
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

      const previousLength = this.data.messages.length
      const answeredRound = this.data.currentRound
      this.setData({ answer: '', busy: true, connectionError: '' })
      postJson('/chat', {
        session_id: this.data.sessionId,
        user_msg: text,
        ...(this.data.version >= 0 ? { version: this.data.version } : {}),
      })
        .then((res) => {
          if (res.record) {
            this.showJointSession(res)
            if (res.conflict && res.status === 'ongoing') {
              const accepted = res.messages[previousLength]
              if (!accepted || accepted.role !== 'user' || accepted.text !== text) {
                this.setData({ answer: restoreText })
                wx.showToast({ title: '记录已更新，请核对当前题目后再提交', icon: 'none' })
              }
            }
            return
          }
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
              roundLabel: answeredRound,
              senderLabel: '用户',
              roleClass: 'role-user',
            }),
            nextMessageId: userId + 1,
          })
          if (text !== '提示' && /^第\s*\d+\s*轮/.test(answeredRound)) this.addRoundLink(answeredRound, userMsgId)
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
      this.endInterview()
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
      if (this.data.busy) return
      wx.showModal({
        title: '结束面试',
        content: '已答内容会保存。完成技术面和 HR 面并进入反问后，可生成联合复盘。确定结束吗？',
        confirmText: '结束并查看',
        cancelText: '继续面试',
        success: (res) => {
          if (res.confirm) {
            this.finishInterview()
          }
        },
      })
    },
    finishInterview() {
      if (!this.data.sessionId) {
        wx.showToast({ title: '会话尚未就绪', icon: 'none' })
        return
      }
      if (this.data.busy) {
        wx.showToast({ title: '请等待当前请求完成后再结束', icon: 'none' })
        return
      }
      this.setData({ busy: true })
      wx.showLoading({ title: '正在生成反馈', mask: true })
      postJson('/finish', { session_id: this.data.sessionId,
        ...(this.data.version >= 0 ? { version: this.data.version } : {}) })
        .then((res) => {
          if (res.record) {
            this.showJointSession(res)
            return
          }
          this.applyBackendState(res)
          const result: FeedbackResult = { score: res.score, feedback: res.feedback || '' }
          result.score = storedScore(result)
          const coachLogs = (wx.getStorageSync(COACH_LOG_KEY) || []) as CoachLog[]
          if (result.score !== null && !coachLogs.some(log => log.sessionId === this.data.sessionId)) {
            const now = Date.now()
            coachLogs.unshift({ sessionId: this.data.sessionId, id: now, time: formatLogTime(now), score: result.score })
            coachLogs.splice(10)
            wx.setStorageSync(COACH_LOG_KEY, coachLogs)
          }

          const userMessages = this.data.messages
            .filter((item) => item.role === 'user')
            .map((item) => item.text)
          const coachAnalysis = buildCoachAnalysis(result, coachLogs, userMessages)

          this.addSystemMessage(result.score === null ? '面试已结束，本场未评分。' :
            `面试已结束，技术面得分 ${result.score} 分。复盘反馈已生成。`, res)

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

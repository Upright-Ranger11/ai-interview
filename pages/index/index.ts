const API_BASE = 'http://127.0.0.1:8765/interviews'
const SESSION_KEY = 'technical-interview-session'

interface Message {
  role: 'ai' | 'user'
  speaker?: string
  text: string
}

interface Dimension {
  得分?: number
  满分?: number
  权重?: number
  原话: string
  证据轮次: number
  补充证据?: { 轮次: number; 原话: string; 末尾原话?: string }[]
  判断: string
  建议: string
}

interface Session {
  id: string
  version: number
  conflict?: boolean
  messages: Message[]
  record: {
    角色: string
    状态: string
    阶段: string
    当前问题: string
    问答: { 轮次: number; 角色?: string; 维度: string; 问题: string; 回答: string }[]
    交接纪要?: { 来源: string; 主题: Record<string, { 证据轮次: number; 要点: string; 待确认: string }> }[]
    反馈: {
      总分: number
      HR汇总?: {
        原始分: number
        总分: number
        满分: number
        最低分项: Record<string, string>
        模拟结论: string
      } | null
      总结?: string
      结论: string
      维度: Record<string, Dimension>
      一票否决: { 原因: string; 证据轮次: number; 原话: string } | null
    } | null
  }
}

interface DisplayMessage extends Message {
  id: number
  checkLabel?: string
  checkClass?: string
}

function request(id: string, method: 'GET' | 'POST', data: object = {}): Promise<Session> {
  return new Promise((resolve, reject) => {
    wx.request({
      url: id ? API_BASE + '/' + id : API_BASE,
      method, data,
      header: { 'content-type': 'application/json' },
      timeout: 200000,
      success(res) {
        if (res.statusCode === 200 || res.statusCode === 201 || res.statusCode === 409) {
          resolve({ ...(res.data as Session), conflict: res.statusCode === 409 })
        } else {
          if (res.statusCode === 404 && id === wx.getStorageSync(SESSION_KEY)) {
            wx.removeStorageSync(SESSION_KEY)
          }
          reject(new Error((res.data as { error?: string }).error || '面试服务请求失败。'))
        }
      },
      fail() { reject(new Error('连接面试服务失败，请检查 Python 服务和网络后重试。')) },
    })
  })
}

Component({
  data: {
    id: '', version: 0, busy: false, error: '', answer: '',
    status: 'loading', statusText: '连接中', roleName: '技术面试官 A', stageText: '',
    currentQuestion: '', answeredCount: 0, progress: 0,
    messages: [] as DisplayMessage[], scrollToView: '',
    feedbackOpen: false, hasReport: false, total: 0, conclusion: '', summary: '',
    hr: null as { total: number; maximum: number; raw: number; conclusion: string; reasons: string[] } | null,
    dimensions: [] as {
      name: string; weight: number; score: number; maximum: number; evidenceRound: number
      judgment: string; suggestion: string; quote: string
      extra: { round: number; quote: string; tail: string }[]
    }[],
    minutes: [] as { source: string; topics: { name: string; round: number; summary: string; gap: string }[] }[],
    veto: null as { reason: string; evidenceRound: number; quote: string } | null,
    details: [] as { round: number; speaker: string; dimension: string; question: string; answer: string }[],
  },
  lifetimes: {
    attached() { this.connect(false) },
  },
  methods: {
    showSession(session: Session) {
      const record = session.record
      const finished = record.状态 !== '进行中'
      const report = record.反馈
      const hr = report && report.HR汇总
      const legacy = ['个人行动与协作', '岗位动机']
      const hrStages = legacy.indexOf(record.阶段) >= 0 ? legacy : [
        '开场与自我介绍', '履历与背景核实', '动机', '稳定性', '协作与冲突案例', '文化与价值观', '薪资、到岗与反问',
      ]
      const stages = ['基础技术知识', '具体项目经验', '模拟排障', ...hrStages, '候选人反问']
      const minutes = (record.交接纪要 || []).map(note => ({
        source: note.来源,
        topics: Object.keys(note.主题).map(name => {
          const topic = note.主题[name]
          return { name, round: topic.证据轮次, summary: topic.要点, gap: topic.待确认 }
        }),
      }))
      this.setData({
        id: session.id, version: session.version,
        roleName: record.角色, status: finished ? 'finished' : 'ongoing',
        statusText: record.状态, stageText: record.阶段,
        currentQuestion: record.当前问题, answeredCount: record.问答.length,
        progress: record.状态 === '已完成' ? 100 : Math.round(100 * Math.max(0, stages.indexOf(record.阶段)) / stages.length),
        minutes,
        messages: session.messages.map((message, id) => ({ ...message, id })),
        scrollToView: 'msg-' + (session.messages.length - 1),
        hasReport: !!report, total: report ? report.总分 : 0, conclusion: report ? report.结论 : '',
        summary: report && report.总结 || '',
        hr: hr ? {
          total: hr.总分, maximum: hr.满分, raw: hr.原始分, conclusion: hr.模拟结论,
          reasons: Object.keys(hr.最低分项).map(name => name + ' · ' + hr.最低分项[name]),
        } : null,
        dimensions: report ? Object.keys(report.维度).map(name => {
          const row = report.维度[name]
          return { name, weight: row.权重 || 0, score: row.得分 || 0, maximum: row.满分 || (row.得分 ? 5 : 0),
            evidenceRound: row.证据轮次,
            judgment: row.判断, suggestion: row.建议, quote: row.原话,
            extra: (row.补充证据 || []).map(item => ({
              round: item.轮次, quote: item.原话, tail: item.末尾原话 || '',
            })),
          }
        }) : [],
        veto: report && report.一票否决 ? { reason: report.一票否决.原因,
          evidenceRound: report.一票否决.证据轮次, quote: report.一票否决.原话 } : null,
        details: record.问答.map(row => ({ round: row.轮次, speaker: row.角色 || '技术面试官 A',
          dimension: row.维度, question: row.问题, answer: row.回答 })),
        feedbackOpen: finished, answer: '', error: '',
      })
      wx.setStorageSync(SESSION_KEY, session.id)
    },
    async connect(fresh: boolean) {
      if (this.data.busy) return
      this.setData({ busy: true, error: '' })
      try {
        const saved = fresh ? '' : wx.getStorageSync(SESSION_KEY)
        const session = saved ? await request(saved, 'GET') : await request('', 'POST')
        this.showSession(session)
      } catch (err) {
        this.setData({ error: (err as Error).message })
      } finally {
        this.setData({ busy: false })
      }
    },
    retryConnect() { this.connect(false) },
    restartInterview() { this.connect(true) },
    onAnswerInput(e: { detail: { value: string } }) { this.setData({ answer: e.detail.value }) },
    async send(answer: string) {
      if (!answer || this.data.busy || this.data.status !== 'ongoing') return
      this.setData({ busy: true, error: '' })
      try {
        const previousLength = this.data.messages.length
        const session = await request(this.data.id, 'POST', { version: this.data.version, answer })
        this.showSession(session)
        if (session.conflict && session.record.状态 === '进行中') {
          const accepted = session.messages[previousLength]
          if (!accepted || accepted.role !== 'user' || accepted.text !== answer) {
            this.setData({ answer, error: '本场面试已有新消息，请确认当前问题后重新提交。' })
          }
        }
      } catch (err) {
        const lostSession = !wx.getStorageSync(SESSION_KEY)
        this.setData({ error: (err as Error).message, status: lostSession ? 'loading' : this.data.status })
      } finally {
        this.setData({ busy: false })
      }
    },
    submitAnswer() { this.send(this.data.answer.trim()) },
    endInterview() {
      if (this.data.busy) return
      wx.showModal({
        title: '提前结束面试',
        content: '将保存已有问答。完成所有考察维度并结束反问后可获得评分。',
        confirmText: '提前结束',
        success: res => { if (res.confirm) this.send('结束') },
      })
    },
    async runCheck(e: { currentTarget: { dataset: { id: number } } }) {
      const index = Number(e.currentTarget.dataset.id)
      const sessionId = this.data.id
      try {
        const saved = await request(sessionId, 'GET')
        if (this.data.id !== sessionId) return
        const original = saved.messages[index]
        const passed = original && original.text === this.data.messages[index].text
        this.setData({
          [`messages[${index}].checkLabel`]: passed ? '已核对记录' : '与记录不符',
          [`messages[${index}].checkClass`]: passed ? 'pass' : 'fail',
        })
      } catch (err) {
        wx.showToast({ title: (err as Error).message, icon: 'none' })
      }
    },
    viewFeedback() { this.setData({ feedbackOpen: true }) },
    closeFeedback() { this.setData({ feedbackOpen: false }) },
    noop() {},
  },
})

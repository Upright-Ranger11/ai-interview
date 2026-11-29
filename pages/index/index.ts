// index.ts
type DimensionName = '基础技术知识' | '具体项目经验' | '模拟排障'

interface DimensionConfig {
  name: DimensionName
  weight: number
}

interface Question {
  id: number
  round: number
  dimension: DimensionName
  depth: string
  title: string
  hint: string
  keywords: string[]
}

interface AnswerRecord {
  round: number
  dimension: DimensionName
  question: string
  answer: string
  score: number
  comment: string
  keywords: string[]
}

interface Message {
  id: number
  role: 'ai' | 'user' | 'system'
  text: string
  score: number | null
  checkLabel?: string
  checkClass?: string
}

interface DimensionFeedback {
  name: DimensionName
  weight: number
  score: number
  fillWidth: number
  evidenceRound: number
  judgment: string
  suggestion: string
  quote: string
}

interface FeedbackResult {
  total: number
  conclusion: string
  summary: string
  dimensions: DimensionFeedback[]
  veto: { reason: string; evidenceRound: number; quote: string } | null
  details: AnswerRecord[]
}

interface CheckContext {
  answerText: string
  question: Question | null
  nextQuestion: Question | null
  score: number | null
  expectedText?: string
}

const ROLE_NAME = '面试官 A（C 语言底层开发）'

const DIMENSIONS: DimensionConfig[] = [
  { name: '基础技术知识', weight: 20 },
  { name: '具体项目经验', weight: 60 },
  { name: '模拟排障', weight: 20 },
]

const QUESTIONS: Question[] = [
  {
    id: 1,
    round: 1,
    dimension: '基础技术知识',
    depth: '主问',
    title: 'C 语言中指针和数组有什么区别？在函数传参时分别会发生什么？',
    hint: '从内存布局、sizeof、数组退化和传参方式说明。',
    keywords: ['指针', '数组', '内存', 'sizeof', '退化', '传参', '地址'],
  },
  {
    id: 2,
    round: 2,
    dimension: '基础技术知识',
    depth: 'L1 澄清',
    title: '你刚才提到的数组退化发生在什么场景？能举一个你写过的例子吗？',
    hint: '说明数组作为函数参数时的行为，并给出具体代码场景。',
    keywords: ['数组', '退化', '函数', '参数', '例子', '代码', '指针'],
  },
  {
    id: 3,
    round: 3,
    dimension: '基础技术知识',
    depth: 'L2 决策',
    title: '如果需要在函数里修改一段动态内存，你会选择二级指针还是返回指针？为什么？',
    hint: '比较接口设计、错误处理与内存所有权。',
    keywords: ['二级指针', '返回', '内存', '函数', '设计', '所有权', '错误'],
  },
  {
    id: 4,
    round: 4,
    dimension: '具体项目经验',
    depth: '主问',
    title: '选一个你亲自写过的 C 程序，你在里面具体负责哪部分？',
    hint: '说清项目背景、你的职责和最终结果。',
    keywords: ['程序', '项目', '负责', '实现', '结果', '模块', '我'],
  },
  {
    id: 5,
    round: 5,
    dimension: '具体项目经验',
    depth: 'L1 澄清',
    title: '这个程序里有一个尚不清楚的边界条件，你当时是怎么确认输入合法性的？',
    hint: '聚焦一个具体边界，说明你观察了什么、如何验证。',
    keywords: ['边界', '输入', '合法', '验证', '检查', '错误', '数据'],
  },
  {
    id: 6,
    round: 6,
    dimension: '具体项目经验',
    depth: 'L4 反思',
    title: '从这个经历里你获得的一点反思是什么？如果换个场景你会怎么迁移？',
    hint: '给出一条可迁移的经验，并说明适用条件。',
    keywords: ['反思', '经验', '迁移', '场景', '以后', '改进', '设计'],
  },
  {
    id: 7,
    round: 7,
    dimension: '模拟排障',
    depth: '主问',
    title: '程序运行时偶发崩溃，但日志不够完整，你会按什么顺序定位？',
    hint: '从复现、缩小范围、工具、假设验证几个角度说。',
    keywords: ['复现', '日志', '定位', '工具', '调试', '假设', '崩溃', '内存'],
  },
  {
    id: 8,
    round: 8,
    dimension: '模拟排障',
    depth: 'L1 澄清',
    title: '如果怀疑是内存越界，你会先检查哪几类代码？',
    hint: '聚焦数组、指针、缓冲区和生命周期。',
    keywords: ['内存', '越界', '数组', '指针', '缓冲区', '生命周期', '检查'],
  },
  {
    id: 9,
    round: 9,
    dimension: '模拟排障',
    depth: 'L2 决策',
    title: '定位到可疑点后，你如何证明它就是根因，而不是巧合？',
    hint: '说明对照实验、最小复现和修复验证。',
    keywords: ['证明', '根因', '复现', '对照', '验证', '修复', '实验'],
  },
]

const HINT_COMMANDS = ['提示', '给个提示', '给我一点提示', '能给个提示吗']
const END_COMMANDS = ['结束']
const NO_QUESTION_COMMANDS = ['没有', '没有了', '无']

function normalizeCommand(text: string): string {
  return text.replace(/\s+/g, '').replace(/[。.!！?？]/g, '')
}

function evaluateAnswer(text: string, question: Question): Pick<AnswerRecord, 'score' | 'comment' | 'keywords'> {
  const normalized = text.replace(/\s+/g, '')
  const hits = question.keywords.filter((word) => normalized.indexOf(word) !== -1)
  const keywordScore = Math.round((hits.length / question.keywords.length) * 55)
  const lengthScore = Math.min(25, Math.floor(normalized.length / 5))
  const structureWords = ['首先', '其次', '最后', '例如', '因此', '结果', '通过', '我负责', '最终', '数据']
  const structureHits = structureWords.filter((word) => normalized.indexOf(word) !== -1).length
  const structureScore = Math.min(20, structureHits * 5)
  const raw = keywordScore + lengthScore + structureScore
  const score = Math.max(1, Math.min(5, Math.round(raw / 20)))

  let comment = '回答较简略，建议围绕题目关键词展开，并补充具体经历或数据。'
  if (score === 5) {
    comment = '回答覆盖了关键要点，结构完整，能体现清晰的判断和证据。'
  } else if (score === 4) {
    comment = '回答基本切题，如果能补充更具体的数据和结果，会更有说服力。'
  } else if (score === 3) {
    comment = '回答有一定内容，但关键点覆盖不足，建议按“结论—案例—结果”组织。'
  }

  return { score, comment, keywords: hits }
}

function buildAiReply(answerText: string, nextQuestion: Question | null): string {
  const prefix = answerText.replace(/\s+/g, '').length > 0 ? '回答已记录。' : '未检测到有效回答。'
  return nextQuestion
    ? `${prefix}第 ${nextQuestion.round} 轮（${nextQuestion.dimension}·${nextQuestion.depth}）：\n${nextQuestion.title}\n提示：${nextQuestion.hint}`
    : `${prefix}面试题到这里。你有什么想问我的吗？直接输入问题，或输入“没有”查看反馈。`
}

function dimensionJudgment(score: number): string {
  if (score >= 5) {
    return '证据充分，回答能覆盖关键要点并体现完整思路。'
  }
  if (score === 4) {
    return '整体较清楚，但部分结论缺少具体证据或量化结果。'
  }
  if (score === 3) {
    return '能够回应题目，但细节和依据不足，判断链条不够完整。'
  }
  return '回答证据较弱，关键概念或经历没有展开。'
}

function dimensionSuggestion(score: number, name: DimensionName): string {
  if (name === '具体项目经验') {
    return '用 STAR 法则重述一个真实项目，明确你负责的模块、关键决策和可量化结果。'
  }
  if (name === '模拟排障') {
    return '按“复现—定位—验证—修复”组织答案，并说明每一步使用什么证据。'
  }
  return '先给结论，再补一段具体代码或内存模型说明，避免只背概念。'
}

function buildFeedback(records: AnswerRecord[]): FeedbackResult {
  const dimensions = DIMENSIONS.map((config) => {
    const rows = records.filter((item) => item.dimension === config.name)
    const score = rows.length > 0 ? Math.max(1, Math.min(5, Math.round(rows.reduce((sum, item) => sum + item.score, 0) / rows.length))) : 1
    const evidence = rows.slice().sort((a, b) => b.score - a.score)[0]
    return {
      name: config.name,
      weight: config.weight,
      score,
      fillWidth: score * 20,
      evidenceRound: evidence ? evidence.round : 0,
      judgment: dimensionJudgment(score),
      suggestion: dimensionSuggestion(score, config.name),
      quote: evidence ? evidence.answer : '未作答',
    }
  })

  const total = Number((dimensions.reduce((sum, item) => sum + item.score * item.weight, 0) / 100).toFixed(1))
  const conclusion = total >= 4.2 ? '强烈推荐' : total >= 3.4 ? '推荐' : total >= 2.5 ? '待定' : '不推荐'
  const vetoRecord = records.find((item) => /简历造假|我作弊|我造假|编造经历/.test(item.answer))
  const veto = vetoRecord
    ? { reason: '回答中出现明确的诚信风险表述。', evidenceRound: vetoRecord.round, quote: vetoRecord.answer }
    : null
  const summary = `已完成 ${records.length}/${QUESTIONS.length} 轮问答，按基础技术知识 20%、具体项目经验 60%、模拟排障 20% 加权。请结合各维度证据轮次复盘。`

  return { total, conclusion, summary, dimensions, veto, details: records }
}

function getComposerMeta(question: Question | null, canSubmit: boolean) {
  if (!canSubmit) {
    return {
      inputPlaceholder: '面试已结束，如需继续练习请重新开始',
      submitLabel: '已结束',
      composerTip: '可查看反馈报告',
    }
  }
  if (question) {
    return {
      inputPlaceholder: '请输入你的回答，输入“提示”获取思考方向…',
      submitLabel: '提交回答',
      composerTip: '提交后进入下一轮',
    }
  }
  return {
    inputPlaceholder: '输入你想问的问题，输入“没有”查看反馈…',
    submitLabel: '发送提问',
    composerTip: '输入“没有”查看反馈',
  }
}

Component({
  options: {
    multipleSlots: true,
  },
  data: {
    status: 'ongoing' as 'ongoing' | 'finished',
    statusText: '面试进行中',
    roleName: ROLE_NAME,
    stageText: '基础技术知识',
    questions: QUESTIONS,
    questionCount: QUESTIONS.length,
    currentIndex: 0,
    displayIndex: 1,
    answeredCount: 0,
    progress: 0,
    currentQuestion: QUESTIONS[0] as Question | null,
    answer: '',
    canSubmit: true,
    inputPlaceholder: '请输入你的回答，输入“提示”获取思考方向…',
    submitLabel: '提交回答',
    composerTip: '提交后进入下一轮',
    messages: [] as Message[],
    records: [] as AnswerRecord[],
    result: null as FeedbackResult | null,
    feedbackOpen: false,
    nextMessageId: 1,
    scrollToView: '',
    checkContexts: {} as Record<number, CheckContext>,
  },
  lifetimes: {
    attached() {
      this.initInterview()
    },
  },
  methods: {
    initInterview() {
      const first = QUESTIONS[0]
      const greeting = `你好，我是${ROLE_NAME}。这场 C 语言底层开发初面会聊基础知识、你的项目和排障思路，最后留时间给你提问。随时输入“结束”可以提前退出，输入“提示”可以获得一个思考方向。`
      const questionText = `第 ${first.round} 轮（${first.dimension}·${first.depth}）：\n${first.title}\n提示：${first.hint}`
      const messages: Message[] = [
        { id: 1, role: 'ai', text: greeting, score: null },
        { id: 2, role: 'ai', text: questionText, score: null },
      ]
      const checkContexts: Record<number, CheckContext> = {
        1: { answerText: '', question: null, nextQuestion: null, score: null, expectedText: greeting },
        2: { answerText: '', question: null, nextQuestion: null, score: null, expectedText: questionText },
      }
      this.setData({
        status: 'ongoing',
        statusText: '面试进行中',
        stageText: first.dimension,
        currentIndex: 0,
        displayIndex: 1,
        answeredCount: 0,
        progress: 0,
        currentQuestion: first,
        answer: '',
        canSubmit: true,
        ...getComposerMeta(first, true),
        messages,
        records: [],
        result: null,
        feedbackOpen: false,
        nextMessageId: 3,
        scrollToView: 'msg-2',
        checkContexts,
      })
    },
    addAiMessage(text: string, context: CheckContext | null, score: number | null = null) {
      const id = this.data.nextMessageId
      const message: Message = { id, role: 'ai', text, score }
      const messages = this.data.messages.concat(message)
      const checkContexts = context
        ? { ...this.data.checkContexts, [id]: context }
        : this.data.checkContexts
      this.setData({
        messages,
        checkContexts,
        nextMessageId: id + 1,
        scrollToView: `msg-${id}`,
      })
    },
    onAnswerInput(e: any) {
      this.setData({ answer: e.detail.value || '' })
    },
    showHint() {
      const question = this.data.currentQuestion
      const text = question ? `思考方向：${question.hint}` : '输入“没有”可以查看反馈报告。'
      this.addAiMessage(text, {
        answerText: '',
        question,
        nextQuestion: null,
        score: null,
        expectedText: text,
      })
      this.setData({ answer: '' })
    },
    submitAnswer() {
      if (!this.data.canSubmit) {
        return
      }
      const text = this.data.answer.trim()
      if (!text) {
        wx.showToast({ title: '请输入回答内容', icon: 'none' })
        return
      }
      const command = normalizeCommand(text)
      if (HINT_COMMANDS.indexOf(command) !== -1) {
        this.showHint()
        return
      }
      if (END_COMMANDS.indexOf(command) !== -1) {
        this.finishInterview()
        return
      }

      const question = this.data.currentQuestion
      if (!question) {
        if (NO_QUESTION_COMMANDS.indexOf(command) !== -1) {
          this.finishInterview()
          return
        }
        const reply = '面试官 A：这个问题涉及招聘安排或录用判断，我这边暂时没有更多信息。还可以继续提问，或输入“没有”查看反馈。'
        const userId = this.data.nextMessageId
        this.setData({
          messages: this.data.messages.concat({ id: userId, role: 'user', text, score: null }),
          nextMessageId: userId + 1,
          answer: '',
        })
        this.addAiMessage(reply, {
          answerText: '',
          question: null,
          nextQuestion: null,
          score: null,
          expectedText: reply,
        })
        return
      }

      const evaluation = evaluateAnswer(text, question)
      const record: AnswerRecord = {
        round: question.round,
        dimension: question.dimension,
        question: question.title,
        answer: text,
        score: evaluation.score,
        comment: evaluation.comment,
        keywords: evaluation.keywords,
      }
      const records = this.data.records.concat(record)
      const nextIndex = this.data.currentIndex + 1
      const nextQuestion = QUESTIONS[nextIndex] || null
      const reply = buildAiReply(text, nextQuestion)

      const userId = this.data.nextMessageId
      this.setData({
        messages: this.data.messages.concat({ id: userId, role: 'user', text, score: null }),
        nextMessageId: userId + 1,
        answer: '',
      })
      this.addAiMessage(
        reply,
        { answerText: text, question, nextQuestion, score: evaluation.score },
        evaluation.score,
      )

      this.setData({
        records,
        currentIndex: nextIndex,
        displayIndex: Math.min(nextIndex + 1, QUESTIONS.length),
        answeredCount: records.length,
        progress: Math.round((records.length / QUESTIONS.length) * 100),
        currentQuestion: nextQuestion,
        canSubmit: true,
        stageText: nextQuestion ? nextQuestion.dimension : '候选人反问',
        ...getComposerMeta(nextQuestion, true),
      })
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

      if (context && typeof context.expectedText === 'string') {
        passed = message.text === context.expectedText
      } else if (context && context.answerText && context.question) {
        const question = context.question
        const nextQuestion = context.nextQuestion
        const expectedA = buildAiReply(context.answerText, nextQuestion)
        const expectedB = buildAiReply(context.answerText, nextQuestion)
        const expectedScore = evaluateAnswer(context.answerText, question).score
        const bankNext = QUESTIONS.find((item) => item.id === question.id + 1) || null
        const contextOk =
          expectedA === expectedB && message.text === expectedA && message.text.indexOf('回答已记录') === 0
        const quoteOk =
          (!nextQuestion && !bankNext) ||
          (!!nextQuestion &&
            !!bankNext &&
            nextQuestion.id === bankNext.id &&
            nextQuestion.round === bankNext.round &&
            nextQuestion.dimension === bankNext.dimension &&
            nextQuestion.depth === bankNext.depth &&
            nextQuestion.title === bankNext.title &&
            nextQuestion.hint === bankNext.hint &&
            message.text.indexOf(bankNext.title) !== -1 &&
            message.text.indexOf(bankNext.hint) !== -1)
        passed = contextOk && quoteOk && context.score === expectedScore && message.score === expectedScore
      }

      this.setData({
        [`messages[${index}].checkLabel`]: passed ? '✓' : '×',
        [`messages[${index}].checkClass`]: passed ? 'pass' : 'fail',
      })
    },
    endInterview() {
      if (this.data.status === 'finished') {
        this.setData({ feedbackOpen: true })
        return
      }
      wx.showModal({
        title: '结束面试',
        content: '结束后将生成反馈报告，未回答的轮次按最低分计入。确定结束吗？',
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
      const answeredRecords = this.data.records
      const allRecords = QUESTIONS.map((question) => {
        return (
          answeredRecords.find((item) => item.round === question.round) || {
            round: question.round,
            dimension: question.dimension,
            question: question.title,
            answer: '未作答',
            score: 1,
            comment: '该轮未作答，建议提前准备常见面试问题。',
            keywords: [],
          }
        )
      })
      const result = buildFeedback(allRecords)
      const answeredCount = allRecords.filter((item) => item.answer !== '未作答').length
      const messageId = this.data.nextMessageId
      const messages = this.data.messages.concat({
        id: messageId,
        role: 'system',
        text: `面试已结束，加权总分 ${result.total}/5，结论：${result.conclusion}。反馈报告已生成，点击查看详细评价。`,
        score: null,
      })

      this.setData({
        messages,
        records: allRecords,
        result,
        status: 'finished',
        statusText: '面试已结束',
        stageText: '已完成',
        answeredCount,
        canSubmit: false,
        currentQuestion: null,
        feedbackOpen: true,
        nextMessageId: messageId + 1,
        scrollToView: `msg-${messageId}`,
        ...getComposerMeta(null, false),
      })
    },
    viewFeedback() {
      if (!this.data.result) {
        wx.showToast({ title: '请先结束面试', icon: 'none' })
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

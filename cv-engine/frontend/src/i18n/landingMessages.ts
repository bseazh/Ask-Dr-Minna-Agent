import type { SupportedLocale } from './index'

export type MomentKey = 'feelings' | 'homework' | 'everyday'

export interface MomentConversation {
  me: string
  hear: string
  tryStep: string
}

export interface LandingCopy {
  skip: string
  navAria: string
  footerNavAria: string
  langAria: string
  momentsTablistAria: string
  factsAria: string
  heroImgAlt: string
  portraitAlt: string
  travelSvgAria: string
  enoughImgAlt: string
  n1: string
  n2: string
  n3: string
  n4: string
  n5: string
  signin: string
  menu: string
  h1: string
  lead: string
  cta: string
  cta2: string
  f1: string
  f1b: string
  f2: string
  f2b: string
  f3: string
  f3b: string
  f4: string
  f4b: string
  wvH: string
  wvP: string
  film: string
  film2: string
  mH: string
  mP: string
  t1: string
  t2: string
  t3: string
  who: string
  mNote: string
  sH: string
  s1: string
  s1b: string
  s2: string
  s2b: string
  s3: string
  s3b: string
  s4: string
  s4b: string
  iH: string
  i1: string
  i1b: string
  i5: string
  i5b: string
  i3: string
  i3b: string
  i4: string
  i4b: string
  i2: string
  i2b: string
  vg1: string
  vg2: string
  vg3: string
  v1: string
  v2: string
  v3: string
  v4: string
  v5: string
  v6: string
  v7: string
  v8: string
  stH: string
  st1: string
  st2: string
  st3: string
  p1: string
  p1b: string
  p2: string
  p2b: string
  p3: string
  p3b: string
  p4: string
  p4b: string
  crH: string
  cr1: string
  cr2: string
  cr3: string
  cr4: string
  tmH: string
  tmP: string
  tm1: string
  tm2: string
  tm3: string
  tm4: string
  mkH: string
  mk1: string
  mk2: string
  mk2b: string
  mk3: string
  mk3b: string
  dH: string
  d1: string
  d2: string
  d3: string
  d4: string
  d5: string
  d6: string
  d7: string
  d8: string
  d9: string
  wEU: string
  wUS: string
  wAS: string
  wBY: string
  rH: string
  sb: string
  sb2: string
  rP: string
  rNote: string
  gH: string
  gP: string
  trH: string
  tr1: string
  tr1b: string
  tr2: string
  tr2b: string
  tr3: string
  tr3b: string
  tr4: string
  tr4b: string
  urgent: string
  qH: string
  faqs: ReadonlyArray<{ q: string; a: string }>
  xH: string
  xP: string
  x1: string
  x1b: string
  x1c: string
  x1Guest: string
  x2: string
  x2b: string
  ft1: string
  ft2: string
  ft3: string
  moments: Record<MomentKey, MomentConversation>
}

export const LANDING_TESTIMONIALS = [
  {
    quote: '“Dr. Minna has been the guiding light for my daughter and our family over the last 13 years…”',
    author: 'Fiona M.',
  },
  {
    quote: '“…we are incredibly fortunate to have her high standard of clinical care available right here in Hong Kong.”',
    author: 'Vincci N.',
  },
  {
    quote: '“Dr Minna Chau genuinely cares for the well-being of our child. … She guided us through the most challenging years.”',
    author: 'Anonymous parent',
  },
  {
    quote: '“Thank you Dr. Minna for your professionalism and sincerity. You helped and supported many mothers and I am one of those.”',
    author: 'Mariana F.',
  },
  {
    quote: '“I am deeply grateful for the exceptional support and guidance provided by Dr. Minna.”',
    author: 'Mother of a teenage boy',
  },
] as const

export const LANDING_SCHOOL_QUOTE = {
  lead: '“Dr. Minna Chau has been a trusted and valued partner of The International School of Macao for nearly 20 years.',
  body: 'Her expertise in supporting children and adolescents in international school settings is exceptional. Fluent in Mandarin, Cantonese, and English, and with a deep understanding of both Eastern and Western cultures, she brings a unique ability to navigate the complex challenges faced by students and their families. Her compassion, professionalism, and cultural insight have made her an invaluable resource to our school community.”',
  author: 'Dr. Howard Stribbell',
} as const

export const landingMessages: Record<SupportedLocale, LandingCopy> = {
  'en-US': {
    skip: 'Skip to content',
    navAria: 'Main',
    footerNavAria: 'Footer',
    langAria: 'Language',
    momentsTablistAria: 'Everyday moments',
    factsAria: 'Dr Minna’s experience',
    heroImgAlt: 'Dr Minna Chau, with an illustrated family flying a swallow kite beside her',
    portraitAlt: 'Dr Minna Chau, seated at an outdoor café table',
    travelSvgAria: 'Lines from Europe, the United States, Asia and beyond meeting in Hong Kong',
    enoughImgAlt: 'An illustrated family of four holding hands while the youngest flies a kite',
    n1: 'Everyday moments',
    n2: 'What’s inside',
    n3: 'Our story',
    n4: 'Families',
    n5: 'FAQ',
    signin: 'Sign in',
    menu: 'Menu',
    h1: 'Understanding children. Supporting parents.',
    lead: 'Talk through the hard moments at home with the AI avatar of Dr Minna Chau, a clinical psychologist trained in school neuropsychology, who has worked with families for more than 20 years.',
    cta: 'Ask for access',
    cta2: 'See an example',
    f1: '20+ years',
    f1b: 'working with children, adolescents and families',
    f2: '100+ schools',
    f2b: 'international schools where she has spoken to parents and teachers',
    f3: 'Around the world',
    f3b: 'families have travelled to Hong Kong to see her',
    f4: '3 languages',
    f4b: 'English, Mandarin and Cantonese',
    wvH: 'Meet the real Dr Minna first',
    wvP: 'On the platform you talk with an AI avatar. Before that, Dr Minna would like to say hello herself.',
    film: 'Welcome video goes here',
    film2: 'Recorded by Dr Minna in person, about one minute, with subtitles',
    mH: 'What did today look like at home?',
    mP: 'Choose a moment you recognise. Each one ends with something small enough to try tonight.',
    t1: 'I shouted, and I regret it',
    t2: 'Homework ends in tears',
    t3: 'All I get is “OK”',
    who: 'Dr Minna’s AI avatar',
    mNote: 'Example conversations, written for this page. Replies in the service are generated by AI.',
    sH: 'One small step at a time',
    s1: 'Say what happened',
    s1b: 'Start with the frustration, the guilt or the worry. You don’t need the right words.',
    s2: 'Feel understood first',
    s2b: 'The conversation makes room for you before it moves to what to do.',
    s3: 'Choose one thing to try',
    s3b: 'One strategy that fits your child and your evening, not a list of ten.',
    s4: 'Come back and talk it over',
    s4b: 'What helped? What didn’t? Adjust it, and try again when you’re ready.',
    iH: 'Support in the way that suits you today',
    i1: 'Talk with Dr Minna’s AI avatar',
    i1b: 'Tell the avatar what is happening at home, and talk it through one step at a time.',
    i5: 'Send a voice message',
    i5b: 'No energy to type? Say it out loud, in your own words and your own language. The AI avatar will listen and reply.',
    i3: 'Listen when you’re worn out',
    i3b: 'Short recordings for tired parents, such as “Three minutes tonight: put down the self-blame”.',
    i4: 'Use a practical tool',
    i4b: 'A visual schedule, a behaviour record sheet and a child development checklist.',
    i2: 'Watch a short video',
    i2b: 'Eight topics parents ask about most. Start with the one on your mind.',
    vg1: 'Feelings and family',
    vg2: 'Development and learning',
    vg3: 'School and screens',
    v1: 'Emotions and behaviour',
    v2: 'ADHD and Executive Functions',
    v3: 'Autism spectrum',
    v4: 'Learning difficulties',
    v5: 'Screens and gaming',
    v6: 'Parent and child relationship',
    v7: 'School issues',
    v8: 'Adolescence',
    stH: 'The psychologist behind the AI',
    st1: 'Dr Minna Chau (周碧潾) grew up in Macau, trained in the United States and built her practice in Hong Kong. Living between cultures shaped the question she has worked on ever since: how do Chinese parents cope when a child is struggling, and what makes it easier to ask for help?',
    st2: 'It was the subject of her doctoral research. It is also what she has heard in the consulting room for more than two decades, from families in Hong Kong, Macau, mainland China and further away.',
    st3: 'Ask Dr Minna began there. Most hard moments happen at home, in the evening, in the language the family speaks. The platform brings her approach to those moments: listen first, find what has already worked, and try one manageable step.',
    p1: 'Macau',
    p1b: 'Childhood',
    p2: 'United States',
    p2b: 'PhD in Clinical Psychology, Ohio University',
    p3: 'Hong Kong',
    p3b: 'Founded Sprout in Motion',
    p4: 'Families everywhere',
    p4b: 'Ask Dr Minna, now preparing its first school pilot',
    crH: 'Training and professional standing',
    cr1: 'PhD in Clinical Psychology, Ohio University',
    cr2: 'Diplomate, American Board of School Neuropsychology',
    cr3: 'Full member, Division of Clinical Psychology, Hong Kong Psychological Society',
    cr4: 'Former clinical supervisor, Master of Counselling programme, The University of Hong Kong',
    tmH: 'She doesn’t do this work alone',
    tmP: 'At Sprout in Motion, Dr Minna leads a team of about 30 specialists who support children, parents and schools together.',
    tm1: 'Psychologists',
    tm2: 'Speech therapists',
    tm3: 'Occupational therapists',
    tm4: 'Behaviour therapists',
    mkH: 'Who makes Ask Dr Minna',
    mk1: 'Shapes the parenting approach and the way the avatar speaks with parents.',
    mk2: 'Clinicians',
    mk2b: 'Will review the parenting content, so that the guidance rests on professional knowledge as well as technology.',
    mk3: 'Production and technology team',
    mk3b: 'Designs and builds the platform with Dr Minna. Thank you for turning an idea from the consulting room into something parents can use at home.',
    dH: 'She looks at how a child learns, as well as how a child feels',
    d1: 'Dr Minna is a clinical psychologist and a Diplomate of the American Board of School Neuropsychology. School neuropsychology looks at how attention, memory, language and thinking skills affect a child’s learning and behaviour at school.',
    d2: 'It means that when a child refuses, melts down or gives up, she asks two questions together: what is this child feeling, and what is this task asking of them?',
    d3: '“He just won’t start his homework.”',
    d4: 'Is he worried about getting it wrong?',
    d5: 'Can he hold all the instructions in mind?',
    d6: 'Is reading the question using up his effort?',
    d7: 'Families around the world have crossed borders to see her',
    d8: 'They have come from Asia, Europe and the United States for her assessment and support in Hong Kong. Her clinical work has also included students at international schools in Asia and boarding schools in the UK and US.',
    d9: 'She understands families living between two languages, two school systems and two sets of expectations. Ask Dr Minna is her way of reaching families who cannot make the journey.',
    wEU: 'Europe',
    wUS: 'United States',
    wAS: 'Asia',
    wBY: 'And beyond',
    rH: 'What schools and families say about Dr Minna',
    sb: '',
    sb2: 'The International School of Macao',
    rP: 'These reviews are from clients of Sprout in Motion, Dr Minna’s centre in Hong Kong. They describe Dr Minna’s work in person, not the AI platform.',
    rNote: 'Excerpts are shown in their original English.',
    gH: 'You don’t have to get full marks. Good enough is enough.',
    gP: 'Losing your temper, running out of ideas or having a bad week does not make you a bad parent. What matters is that you can come back, repair and try again. That is a good enough parent.',
    trH: 'Clear about what this is, and what it isn’t',
    tr1: 'You are talking to AI',
    tr1b: 'The avatar uses Dr Minna’s likeness and voice. She is not replying in person, and AI can be wrong. Use your own judgement.',
    tr2: 'It is parenting education',
    tr2b: 'It does not diagnose, assess or treat, and it does not replace your doctor, psychologist or school.',
    tr3: 'Your conversations are protected',
    tr3b: 'They are stored encrypted for 60 days. Only Dr Minna or authorised staff may review them, for safety. They are not used to train AI or passed to your school.',
    tr4: 'Leave out your child’s name',
    tr4b: 'An age and a nickname are enough for a useful conversation. Accounts are for adults only.',
    urgent: 'If someone is in immediate danger, don’t wait for an AI reply. Call 999 in Hong Kong or Macau, or 110 / 120 in mainland China. Elsewhere, call your local emergency number.',
    qH: 'Questions parents ask',
    faqs: [
      {
        q: 'Is it really Dr Minna I’m talking to?',
        a: 'No. You are talking to an AI avatar that uses her likeness and voice, and draws on her parenting approach. Dr Minna does not answer in person.',
      },
      {
        q: 'My child has ADHD or is autistic. Can it help?',
        a: 'It can help you think through everyday situations, and the video library covers ADHD, autism and learning difficulties. It cannot assess your child or advise on treatment. Please take those questions to a qualified professional.',
      },
      {
        q: 'Which languages can I use?',
        a: 'The platform is being built for English, Mandarin and Cantonese, with screens in English, Simplified Chinese and Traditional Chinese.',
      },
      {
        q: 'How do I get an account?',
        a: 'Access opens through schools first. If your school is taking part, ask your school contact for an invite code. It works in your web browser, so there is no app to install.',
      },
      {
        q: 'Will my school see what I say?',
        a: 'No. Your school does not receive your conversations.',
      },
      {
        q: 'Can I delete my information?',
        a: 'Yes. You can withdraw consent and ask for your conversations and account details to be deleted. Some records may be kept where the law requires it.',
      },
    ],
    xH: 'Start with one conversation',
    xP: 'Ask Dr Minna is opening through schools first.',
    x1: 'For parents',
    x1b: 'Have an invite code from your school? Sign up in your browser.',
    x1c: 'Sign in or sign up',
    x1Guest: 'Try guest preview',
    x2: 'For schools',
    x2b: 'Offer families guidance between meetings, alongside your counselling team.',
    ft1: 'by SproutsMotion AI. Parenting education and support for adults. Not diagnosis, therapy or emergency care.',
    ft2: 'Privacy and safety',
    ft3: 'Production and technology:',
    moments: {
      feelings: {
        me: 'I shouted at my child, and I regret it.',
        hear: 'That’s a heavy feeling to carry. Being upset about it shows how much this matters to you.',
        tryStep: 'You could start with: “I was too loud. I’m sorry. Let’s try again.”',
      },
      homework: {
        me: 'Homework ends in tears.',
        hear: 'That sounds exhausting for both of you. It may not be laziness, and it doesn’t mean you’re failing.',
        tryStep: 'Feelings first, then homework.',
      },
      everyday: {
        me: 'I ask about school. All I get is “OK”.',
        hear: 'It can sting when you want to be close and the door seems shut.',
        tryStep: 'Try something smaller: “Was there a moment today that made you laugh?”',
      },
    },
  },

  'zh-CN': {
    skip: '跳到正文',
    navAria: '主导航',
    footerNavAria: '页脚导航',
    langAria: '语言切换',
    momentsTablistAria: '日常时刻示例',
    factsAria: '周碧潾博士的资历与经验',
    heroImgAlt: '周碧潾博士，身旁是一幅一家人放燕子风筝的插画',
    portraitAlt: '周碧潾博士坐在户外咖啡桌旁',
    travelSvgAria: '来自欧洲、美国、亚洲和更远地方的连线汇聚到香港',
    enoughImgAlt: '一家四口手牵手、最小的孩子在放风筝的插画',
    n1: '日常时刻',
    n2: '平台内容',
    n3: '我们的故事',
    n4: '家长心声',
    n5: '常见问题',
    signin: '登录',
    menu: '菜单',
    h1: '读懂孩子，也懂父母。',
    lead: '在家遇到难熬的时刻，可以和周碧潾博士（Dr Minna）的 AI 分身聊一聊。周博士是临床心理学家，受过学校神经心理学专业训练，陪伴孩子和家庭已有 20 多年。',
    cta: '申请使用',
    cta2: '看一个例子',
    f1: '20 多年',
    f1b: '儿童、青少年及家庭工作经验',
    f2: '100 多所学校',
    f2b: '曾为国际学校的家长和老师举办讲座',
    f3: '世界各地',
    f3b: '都有家庭专程到香港找她',
    f4: '3 种语言',
    f4b: '普通话、粤语和英语',
    wvH: '先认识真正的 Dr Minna',
    wvP: '在平台上，和你对话的是 AI 分身。在那之前，Dr Minna 想亲自和你打个招呼。',
    film: '欢迎短片放在这里',
    film2: '由 Dr Minna 本人录制，约一分钟，附字幕',
    mH: '今天，家里过得怎么样？',
    mP: '选一个你熟悉的时刻。每一个最后，都有一件今晚就能试试的小事。',
    t1: '吼完孩子，我很后悔',
    t2: '写作业写到哭',
    t3: '他只说“还行”',
    who: 'Dr Minna 的 AI 分身',
    mNote: '以上对话是为本页面编写的示例。平台中的回复由 AI 生成。',
    sH: '一次，只走一小步',
    s1: '说说发生了什么',
    s1b: '从烦躁、内疚或担心说起都可以，不用想好怎么说。',
    s2: '先被理解',
    s2b: '先听你说，再谈怎么做。',
    s3: '选一件事试试',
    s3b: '一个适合你家孩子、适合今晚的方法，而不是一张长长的清单。',
    s4: '回来再聊聊',
    s4b: '哪里有用？哪里没用？调整一下，准备好了再试。',
    iH: '今天需要哪种支持，由你来选',
    i1: '和 Dr Minna 的 AI 分身聊聊',
    i1b: '把家里发生的事告诉 AI 分身，一步一步慢慢理清楚。',
    i5: '发一条语音',
    i5b: '累得不想打字？用自己的话、自己的语言说出来就好。AI 分身会听你说，再回复你。',
    i3: '累的时候，听一听',
    i3b: '给疲惫父母的短音频，例如《今晚三分钟：放下自责》。',
    i4: '用一个实用工具',
    i4b: '视觉时间表、行为记录表和孩子发展检查清单。',
    i2: '看一段短视频',
    i2b: '家长最常问的八个主题，可以从你最关心的那个看起。',
    vg1: '情绪与家庭',
    vg2: '发展与学习',
    vg3: '学校与屏幕',
    v1: '情绪与行为',
    v2: 'ADHD 与执行功能',
    v3: '自闭谱系',
    v4: '学习困难',
    v5: '电子产品与游戏',
    v6: '亲子关系',
    v7: '学校问题',
    v8: '青春期',
    stH: 'AI 背后的心理学家',
    st1: '周碧潾博士（Dr Minna Chau）在澳门长大，在美国受训，在香港执业。在不同文化之间生活，让她一直在思考一个问题：孩子遇到困难时，中国父母是怎么撑过来的？怎样才能让求助变得容易一些？',
    st2: '这是她博士研究的主题，也是二十多年来她在咨询室里反复听到的心声。这些家庭来自香港、澳门、中国内地和更远的地方。',
    st3: 'Ask Dr Minna 就从这里开始。最难熬的时刻，往往发生在家里，在晚上，用的是一家人自己的语言。平台希望把她的方式带到这些时刻：先倾听，找出曾经有用的做法，再试一小步。',
    p1: '澳门',
    p1b: '成长',
    p2: '美国',
    p2b: '俄亥俄大学临床心理学博士',
    p3: '香港',
    p3b: '创办 Sprout in Motion',
    p4: '世界各地的家庭',
    p4b: 'Ask Dr Minna，正在筹备首个学校试点',
    crH: '专业训练与资历',
    cr1: '美国俄亥俄大学临床心理学博士',
    cr2: '美国学校神经心理学委员会认证专家',
    cr3: '香港心理学会临床心理学组正式会员',
    cr4: '曾任香港大学辅导学硕士课程临床督导',
    tmH: '她的背后，有一个团队',
    tmP: '在 Sprout in Motion，周博士带领约 30 位专业人员，一起支持孩子、家长和学校。',
    tm1: '心理学家',
    tm2: '言语治疗师',
    tm3: '职业治疗师',
    tm4: '行为治疗师',
    mkH: '谁在打造 Ask Dr Minna',
    mk1: '确立育儿理念，也决定 AI 分身怎样和家长说话。',
    mk2: '临床专业人员',
    mk2b: '将会审核育儿内容，让平台的建议不只依靠技术，也有专业知识作为基础。',
    mk3: '制作与技术团队',
    mk3b: '与 Dr Minna 一起设计和开发平台。感谢他们，把咨询室里的一个想法，变成家长在家就能用的工具。',
    dH: '她看孩子的感受，也看孩子怎样学习',
    d1: '周博士是临床心理学家，也是美国学校神经心理学委员会认证专家。学校神经心理学关注的是：专注力、记忆、语言和思维能力，怎样影响孩子在学校的学习和行为。',
    d2: '所以当孩子抗拒、崩溃或放弃时，她会同时问两个问题：孩子现在是什么感受？这件事对他的要求是什么？',
    d3: '“他就是不肯开始写作业。”',
    d4: '他是不是怕做错？',
    d5: '这么多步骤，他记得住吗？',
    d6: '光是读懂题目，是不是就已经很费力？',
    d7: '世界各地的家庭，专程来见她',
    d8: '他们从亚洲、欧洲和美国来到香港，找她做评估和寻求支持。她的临床工作也包括亚洲国际学校以及英美寄宿学校的学生。',
    d9: '她理解生活在两种语言、两种学校制度、两套期望之间的家庭。Ask Dr Minna 希望陪伴那些没办法专程前来的家庭。',
    wEU: '欧洲',
    wUS: '美国',
    wAS: '亚洲',
    wBY: '还有更远的地方',
    rH: '学校和家长眼中的 Dr Minna',
    sb: '中文翻译：近 20 年来，周碧潾博士一直是澳门国际学校信赖和珍视的合作伙伴。她在国际学校环境中支持儿童和青少年的专业能力十分出色。她能说流利的普通话、粤语和英语，对东西方文化都有深刻理解，因此特别能够应对学生和家庭面对的复杂挑战。她的关怀、专业精神和文化洞察力，使她成为我们学校社群非常宝贵的支持。',
    sb2: '澳门国际学校',
    rP: '这些评价来自 Dr Minna 在香港创办的 Sprout in Motion 的客户，说的是 Dr Minna 本人的服务，不是 AI 平台。',
    rNote: '评价摘录保留英文原文。',
    gH: '不用做到一百分，刚刚好就够了。',
    gP: '发过脾气、没了办法、过了糟糕的一周，都不代表你是不好的父母。重要的是愿意回来，修复关系，再试一次。这就是刚刚好的父母。',
    trH: '说清楚：这是什么，不是什么',
    tr1: '和你对话的是 AI',
    tr1b: 'AI 分身使用 Dr Minna 的形象和声音，并不是她本人在回复。AI 也会出错，请自行判断。',
    tr2: '这是育儿教育',
    tr2b: '平台不提供诊断、评估或治疗，也不能取代医生、心理学家或学校。',
    tr3: '对话受到保护',
    tr3b: '对话会加密保存 60 天，只有 Dr Minna 或获授权人员可为安全目的查看，不会用于训练 AI，也不会交给学校。',
    tr4: '不需要孩子的真名',
    tr4b: '账号只供成年人使用。请不要写出孩子的真实姓名，年龄和小名就够了。',
    urgent: '如果有人正处于危险之中，请不要等待 AI 回复。香港、澳门请拨打 999，中国内地请拨打 110 / 120，其他地区请拨打当地紧急电话。',
    qH: '家长常问的问题',
    faqs: [
      {
        q: '和我说话的真的是 Dr Minna 吗？',
        a: '不是。和你对话的是 AI 分身，它使用 Dr Minna 的形象和声音，并参考她的育儿方法。Dr Minna 本人不会直接回复。',
      },
      {
        q: '我的孩子有 ADHD 或自闭症，平台能帮上忙吗？',
        a: '它可以陪你梳理日常情况，视频库也涵盖 ADHD、自闭症和学习困难。但它不能评估孩子，也不能提供治疗建议，这些问题请咨询合资格的专业人士。',
      },
      {
        q: '可以用哪些语言？',
        a: '平台正在开发普通话、粤语和英语对话，界面提供简体中文、繁体中文和英文。',
      },
      {
        q: '怎样开通账号？',
        a: '平台会先通过学校开放。如果你的学校参与其中，请向学校联系人索取邀请码。用浏览器就能打开，不需要安装 App。',
      },
      {
        q: '学校会看到我说的话吗？',
        a: '不会。学校不会收到你的对话内容。',
      },
      {
        q: '可以删除我的资料吗？',
        a: '可以。你可以撤回同意，并要求删除对话记录和账号资料。法律要求保留的部分记录除外。',
      },
    ],
    xH: '从一次对话开始',
    xP: 'Ask Dr Minna 会先通过学校开放。',
    x1: '家长',
    x1b: '已经有学校的邀请码？用浏览器就能注册。',
    x1c: '登录或注册',
    x1Guest: '访客预览体验',
    x2: '学校',
    x2b: '在每次家校沟通之间，为家庭多添一份支持，与学校的辅导团队相互配合。',
    ft1: '由 SproutsMotion AI 开发。为成年家长提供育儿教育与支持，不提供诊断、治疗或紧急服务。',
    ft2: '隐私与安全',
    ft3: '制作与技术：',
    moments: {
      feelings: {
        me: '我吼了孩子，心里很后悔。',
        hear: '这种感觉压在心里很不好受。你会难过，是因为你很在乎。',
        tryStep: '可以从这一句开始：“刚才我太大声了，对不起。我们再来一次。”',
      },
      homework: {
        me: '他写作业写到哭。',
        hear: '听起来你们俩都累坏了。这不一定是懒，也不代表你教得不好。',
        tryStep: '先照顾情绪，再写作业。',
      },
      everyday: {
        me: '问他学校怎么样，他只说“还行”。',
        hear: '你想靠近他，他却好像把门关上了，这种感觉不好受。',
        tryStep: '试着问得小一点：“今天有没有哪一刻，让你笑出来了？”',
      },
    },
  },

  // Traditional Chinese in formal written Chinese (書面語)
  'zh-TW': {
    skip: '跳到正文',
    navAria: '主導覽',
    footerNavAria: '頁尾導覽',
    langAria: '語言切換',
    momentsTablistAria: '日常時刻例子',
    factsAria: '周碧潾博士的資歷與經驗',
    heroImgAlt: '周碧潾博士，身旁是一幅一家人放燕子風箏的插畫',
    portraitAlt: '周碧潾博士坐在戶外咖啡桌旁',
    travelSvgAria: '來自歐洲、美國、亞洲和更遠地方的連線匯聚到香港',
    enoughImgAlt: '一家四口手牽手、最小的孩子在放風箏的插畫',
    n1: '日常時刻',
    n2: '平台內容',
    n3: '我們的故事',
    n4: '家長心聲',
    n5: '常見問題',
    signin: '登入',
    menu: '選單',
    h1: '讀懂孩子，也懂父母。',
    lead: '在家中遇到難熬的時刻，可以和周碧潾博士（Dr Minna）的 AI 分身談一談。周博士是臨床心理學家，受過學校神經心理學專業訓練，陪伴孩子和家庭已有 20 多年。',
    cta: '申請使用',
    cta2: '看一個例子',
    f1: '20 多年',
    f1b: '兒童、青少年及家庭工作經驗',
    f2: '100 多所學校',
    f2b: '曾為國際學校的家長和老師主持講座',
    f3: '世界各地',
    f3b: '都有家庭專程到香港找她',
    f4: '3 種語言',
    f4b: '廣東話、普通話和英語',
    wvH: '先認識真正的 Dr Minna',
    wvP: '在平台上，與你對話的是 AI 分身。在此之前，Dr Minna 想親自和你打個招呼。',
    film: '歡迎短片將放在這裏',
    film2: '由 Dr Minna 本人錄製，約一分鐘，附字幕',
    mH: '今天，家裏過得怎麼樣？',
    mP: '選一個你熟悉的時刻。每一個的最後，都有一件今晚就可以試試的小事。',
    t1: '罵完孩子，我很後悔',
    t2: '做功課做到哭',
    t3: '他只說「還好」',
    who: 'Dr Minna 的 AI 分身',
    mNote: '以上對話是為本頁面編寫的例子。平台中的回覆由 AI 產生。',
    sH: '每次只走一小步',
    s1: '說說發生了甚麼事',
    s1b: '由煩躁、內疚或擔心說起都可以，不用先想好怎樣說。',
    s2: '先被理解',
    s2b: '先聽你說，再談怎樣做。',
    s3: '選一件事試試',
    s3b: '一個適合你的孩子、適合今晚的方法，而不是一張長長的清單。',
    s4: '回來再談談',
    s4b: '哪裏有幫助？哪裏沒有？調整一下，準備好再試。',
    iH: '今天需要哪種支援，由你選擇',
    i1: '與 Dr Minna 的 AI 分身對話',
    i1b: '把家中發生的事告訴 AI 分身，一步一步慢慢理清。',
    i5: '傳送語音訊息',
    i5b: '累得不想打字？用自己的話、自己的語言說出來就可以。AI 分身會聽你說，再回覆你。',
    i3: '疲累的時候，聽一聽',
    i3b: '給疲累父母的短錄音，例如《今晚三分鐘：放下自責》。',
    i4: '使用實用工具',
    i4b: '視覺時間表、行為記錄表和兒童發展檢查清單。',
    i2: '看一段短片',
    i2b: '家長最常問的八個主題，可以由你最關心的一個看起。',
    vg1: '情緒與家庭',
    vg2: '發展與學習',
    vg3: '學校與屏幕',
    v1: '情緒與行為',
    v2: 'ADHD 與執行功能',
    v3: '自閉症譜系',
    v4: '學習困難',
    v5: '電子產品與遊戲',
    v6: '親子關係',
    v7: '學校問題',
    v8: '青春期',
    stH: 'AI 背後的心理學家',
    st1: '周碧潾博士（Dr Minna Chau）在澳門長大，在美國受訓，在香港執業。在不同文化之間生活，讓她一直思考一個問題：孩子遇到困難時，華人父母是怎樣熬過來的？怎樣才能讓求助變得容易一些？',
    st2: '這是她博士研究的主題，也是二十多年來她在輔導室裏反覆聽到的心聲。這些家庭來自香港、澳門、中國內地和更遠的地方。',
    st3: 'Ask Dr Minna 就由這裏開始。最難熬的時刻，往往發生在家中，在晚上，說的是一家人自己的語言。平台希望把她的方式帶到這些時刻：先聆聽，找出曾經有用的做法，再試一小步。',
    p1: '澳門',
    p1b: '成長',
    p2: '美國',
    p2b: '俄亥俄大學臨床心理學博士',
    p3: '香港',
    p3b: '創辦 Sprout in Motion',
    p4: '世界各地的家庭',
    p4b: 'Ask Dr Minna，正籌備首個學校試點',
    crH: '專業訓練與資歷',
    cr1: '美國俄亥俄大學臨床心理學博士',
    cr2: '美國學校神經心理學委員會認證專家',
    cr3: '香港心理學會臨床心理學組正式會員',
    cr4: '曾任香港大學輔導學碩士課程臨床督導',
    tmH: '她的背後，有一個團隊',
    tmP: '在 Sprout in Motion，周博士帶領約 30 位專業人員，一起支援孩子、家長和學校。',
    tm1: '心理學家',
    tm2: '言語治療師',
    tm3: '職業治療師',
    tm4: '行為治療師',
    mkH: '誰在打造 Ask Dr Minna',
    mk1: '確立育兒理念，也決定 AI 分身怎樣與家長對話。',
    mk2: '臨床專業人員',
    mk2b: '將會審核育兒內容，讓平台的建議不只依靠技術，也有專業知識作為基礎。',
    mk3: '製作與技術團隊',
    mk3b: '與 Dr Minna 一起設計和開發平台。感謝他們，把輔導室裏的一個想法，變成家長在家中也能使用的工具。',
    dH: '她看孩子的感受，也看孩子怎樣學習',
    d1: '周博士是臨床心理學家，也是美國學校神經心理學委員會認證專家。學校神經心理學關注的是：專注力、記憶、語言和思考能力，怎樣影響孩子在學校的學習和行為。',
    d2: '所以當孩子抗拒、崩潰或放棄時，她會同時問兩個問題：孩子現在有甚麼感受？這件事對他有甚麼要求？',
    d3: '「他就是不肯開始做功課。」',
    d4: '他是不是怕做錯？',
    d5: '這麼多步驟，他記得住嗎？',
    d6: '單是讀懂題目，是不是已經很吃力？',
    d7: '世界各地的家庭，專程來見她',
    d8: '他們從亞洲、歐洲和美國來到香港，找她做評估和尋求支援。她的臨床工作也包括亞洲國際學校，以及英美寄宿學校的學生。',
    d9: '她理解生活在兩種語言、兩種學校制度、兩套期望之間的家庭。Ask Dr Minna 希望陪伴那些未能專程前來的家庭。',
    wEU: '歐洲',
    wUS: '美國',
    wAS: '亞洲',
    wBY: '還有更遠的地方',
    rH: '學校和家長眼中的 Dr Minna',
    sb: '中文翻譯：近 20 年來，周碧潾博士一直是澳門國際學校信賴和珍視的合作夥伴。她在國際學校環境中支援兒童和青少年的專業能力十分出色。她能說流利的普通話、廣東話和英語，對東西方文化都有深刻理解，因此特別能夠應對學生和家庭面對的複雜挑戰。她的關懷、專業精神和文化洞察力，使她成為我們學校社群非常寶貴的支援。',
    sb2: '澳門國際學校',
    rP: '這些評價來自 Dr Minna 在香港創辦的 Sprout in Motion 的客戶，說的是 Dr Minna 本人的服務，不是 AI 平台。',
    rNote: '評價節錄保留英文原文。',
    gH: '不用做到一百分，剛剛好就足夠。',
    gP: '發過脾氣、想不到辦法、熬過糟糕的一個星期，都不代表你是不好的父母。重要的是願意回來，修補關係，再試一次。這就是剛剛好的父母。',
    trH: '說清楚：這是甚麼，不是甚麼',
    tr1: '與你對話的是 AI',
    tr1b: 'AI 分身使用 Dr Minna 的形象和聲音，但並非她本人回覆。AI 也會出錯，請自行判斷。',
    tr2: '這是親職教育',
    tr2b: '平台不提供診斷、評估或治療，也不能取代醫生、心理學家或學校。',
    tr3: '對話受到保護',
    tr3b: '對話會加密保存 60 日，只有 Dr Minna 或獲授權人員可為安全目的查閱，不會用於訓練 AI，也不會交給學校。',
    tr4: '不需要孩子的真實姓名',
    tr4b: '帳戶只供成年人使用。請不要寫出孩子的真實姓名，年齡和暱稱已經足夠。',
    urgent: '如果有人正處於危險之中，請不要等待 AI 回覆。香港、澳門請致電 999，中國內地請致電 110 / 120，其他地區請致電當地緊急電話。',
    qH: '家長常問的問題',
    faqs: [
      {
        q: '與我對話的真的是 Dr Minna 嗎？',
        a: '不是。與你對話的是 AI 分身，它使用 Dr Minna 的形象和聲音，並參考她的育兒方法。Dr Minna 本人不會直接回覆。',
      },
      {
        q: '我的孩子有 ADHD 或自閉症，平台能幫上忙嗎？',
        a: '它可以陪你梳理日常情況，影片庫也涵蓋 ADHD、自閉症和學習困難。但它不能評估孩子，也不能提供治療建議，這些問題請諮詢合資格的專業人士。',
      },
      {
        q: '可以使用哪些語言？',
        a: '平台正在開發廣東話、普通話和英語對話，介面提供繁體中文、簡體中文和英文。',
      },
      {
        q: '怎樣開立帳戶？',
        a: '平台會先經學校開放。如果你的學校有參與，請向學校聯絡人索取邀請碼。使用瀏覽器即可開啟，不需要安裝應用程式。',
      },
      {
        q: '學校會看到我說的話嗎？',
        a: '不會。學校不會收到你的對話內容。',
      },
      {
        q: '可以刪除我的資料嗎？',
        a: '可以。你可以撤回同意，並要求刪除對話記錄和帳戶資料。法律規定須保留的部分記錄除外。',
      },
    ],
    xH: '由一次對話開始',
    xP: 'Ask Dr Minna 會先經學校開放。',
    x1: '家長',
    x1b: '已有學校的邀請碼？使用瀏覽器即可登記。',
    x1c: '登入或登記',
    x1Guest: '訪客預覽體驗',
    x2: '學校',
    x2b: '在每次家校會面之間，為家庭多添一份支援，與學校的輔導團隊互相配合。',
    ft1: '由 SproutsMotion AI 開發。為成年家長提供親職教育與支援，不提供診斷、治療或緊急服務。',
    ft2: '私隱與安全',
    ft3: '製作與技術：',
    moments: {
      feelings: {
        me: '我罵了孩子，事後很後悔。',
        hear: '這種感覺壓在心裏，真的不好受。你會難過，是因為你很在乎。',
        tryStep: '可以由這一句開始：「剛才我太大聲了，對不起。我們再來一次。」',
      },
      homework: {
        me: '孩子做功課做到哭。',
        hear: '聽起來，你們兩個都很累了。這未必是懶惰，也不代表你教得不好。',
        tryStep: '先照顧情緒，再做功課。',
      },
      everyday: {
        me: '問他學校生活怎麼樣，他只說「還好」。',
        hear: '你想靠近他，他卻好像把門關上了，這種感覺不好受。',
        tryStep: '試着問得小一點：「今天有沒有哪一刻，讓你笑了出來？」',
      },
    },
  },
}

export function getLandingCopy(locale: string): LandingCopy {
  if (locale === 'zh-CN' || locale === 'zh-TW' || locale === 'en-US') {
    return landingMessages[locale]
  }
  return landingMessages['en-US']
}

const el = id => document.getElementById(id)
const uuid = () => crypto.randomUUID()
const api = "/api/v1/"
const role = el("role")
const tokens = new Map()
const ids = JSON.parse(sessionStorage.getItem("ids") || "{}")
const login = new URLSearchParams(location.hash.slice(1)).get("login")
if (login) history.replaceState(null, "", "/docs")

let ui, spec, timer
let submittedKey
let unlocked = false
let busy = false
el("key").value = ids.key || uuid()

function report(text, error = false) {
  el("report").textContent = text
  el("report").className = error ? "error" : ""
}

function controls() {
  document.body.classList.toggle("demo-auth", unlocked && Boolean(role.value))
  role.disabled = !unlocked
  for (const id of ["course", "assignment", "submission"]) {
    el(id + "Id").value = ids[id] || ""
  }
  for (const button of document.querySelectorAll("#demo button")) {
    button.disabled = busy || !unlocked
  }
  if (!unlocked || busy) return
  el("createAssignment").disabled = !ids.course
  el("submit").disabled = !ids.assignment
  for (const id of ["refresh", "webhook", "review", "readReview"]) {
    el(id).disabled = !ids.submission
  }
  el("review").textContent = ids.review ? "4. Изменить оценку" : "4. Оценить"
}

async function helper(path, data, code) {
  const headers = {"Content-Type": "application/json"}
  if (code) headers["X-Demo-Login"] = code
  const response = await fetch("/demo/" + path, {method: "POST", headers, body: JSON.stringify(data)})
  if (response.status === 401) {
    unlocked = false
    role.value = ""
    controls()
    throw Error("Для входа открой demo.command двойным щелчком. Обычный Swagger ниже доступен с твоим JWT.")
  }
  if (!response.ok) throw Error("Ошибка деморежима " + response.status)
  return response.json()
}

async function auth(user, code) {
  const cached = tokens.get(user)
  if (cached && cached.until > Date.now()) return cached.value
  const {token} = await helper("token/" + user, undefined, code)
  const value = "Bearer " + token
  tokens.set(user, {value, until: Date.now() + 50 * 60 * 1000})
  return value
}

function course() {
  return {title: el("course").value, professor_id: 1, student_ids: [10], status: "PUBLISHED"}
}

function assignment() {
  return {title: el("assignment").value, course_id: ids.course}
}

function submission() {
  return {assignment_id: ids.assignment, solution: el("solution").value}
}

function eventBody() {
  return {event: "submission.completed", submission_id: ids.submission, event_id: ids.event}
}

function examples() {
  const schema = structuredClone(spec)
  const paths = schema.paths
  const params = schema.components.parameters
  const key = el("key").value
  for (const [path, item] of Object.entries(paths)) {
    const resource = path.split("/")[3]
    const id = {courses: ids.course, assignments: ids.assignment, submissions: ids.submission}[resource]
    if (id && item.parameters) item.parameters = [{...params.ResourceId, example: id}]
    if (item.post && path.startsWith(api)) {
      item.post.parameters = [{...params.IdempotencyKey, example: path === api + "submissions" ? key : uuid()}]
    }
  }
  const bodies = {
    courses: course(),
    "submissions/{id}/review": {grade: 95, comment: "Верно"}
  }
  if (ids.course) bodies.assignments = assignment()
  if (ids.assignment) bodies.submissions = submission()
  for (const [path, body] of Object.entries(bodies)) {
    paths[api + path].post.requestBody.content["application/json"].example = body
  }
  const updates = {
    "courses/{id}": {title: "Основы Python", status: "PUBLISHED"},
    "assignments/{id}": {description: "Выведи сумму двух целых чисел"},
    "submissions/{id}/review": {grade: 100, comment: "Исправления приняты"}
  }
  for (const [path, body] of Object.entries(updates)) {
    paths[api + path].patch.requestBody.content["application/json"].example = body
  }
  const hook = paths["/webhooks/checker"].post
  if (ids.submission) hook.requestBody.content["application/json"].example = eventBody()
  if (unlocked) {
    hook.description = (hook.description || "") + "\n\nВ деморежиме оставь оба заголовка пустыми для автоматической подписи."
    for (const param of hook.parameters) param.required = false
  }
  schema.components.schemas.Body_upload_artifact.properties.file.format = "binary"
  return schema
}

function save() {
  ids.key = el("key").value
  sessionStorage.setItem("ids", JSON.stringify(ids))
  if (ui) ui.specActions.updateJsonSpec(examples())
}

async function intercept(req) {
  const url = new URL(req.url, location.href)
  if (url.origin !== location.origin || !unlocked) return req
  if (url.pathname.startsWith(api) && role.value) {
    const path = url.pathname.replace(/\/[0-9a-f-]{36}(?=\/|$)/i, "/{id}")
    const roles = spec.paths[path]?.[req.method.toLowerCase()]?.["x-roles"]
    const user = role.value === "auto" ? roles?.[0] : role.value
    if (user) {
      req.headers.Authorization = await auth(user)
      report(req.method + " " + url.pathname + " · " + user)
    }
  }
  if (url.pathname === api + "submissions" && req.method === "POST") {
    submittedKey = req.headers["Idempotency-Key"]
  }
  if (url.pathname === "/webhooks/checker" && !req.headers["X-Webhook-Signature"] && !req.headers["X-Webhook-Timestamp"]) {
    const signed = await helper("signature", JSON.parse(req.body))
    req.body = signed.body
    Object.assign(req.headers, signed.headers)
  }
  return req
}

function remember(path, item, key) {
  if (path === api + "courses" && ids.course !== item.id) {
    el("course").value = item.title
    ids.course = item.id
    ids.assignment = null
    clearSubmission()
  } else if (path === api + "assignments" && ids.assignment !== item.id) {
    el("assignment").value = item.title
    ids.course = item.course_id
    ids.assignment = item.id
    clearSubmission()
  } else if (path === api + "submissions" && ids.submission !== item.id) {
    if (key) el("key").value = key
    el("solution").value = item.solution
    ids.assignment = item.assignment_id
    ids.submission = item.id
    ids.event = uuid()
    ids.review = null
    monitor(item.id)
  } else if (path === reviewPath()) {
    ids.review = true
    el("grade").value = item.grade
  } else return
  controls()
  save()
}

function trackResponse(response) {
  if (!unlocked) return response
  const path = new URL(response.url, location.href).pathname
  if (response.status === 201 && response.body?.id) {
    remember(path, response.body, submittedKey)
    report("201 · Запись сохранена · " + response.body.id)
  }
  if (response.status === 204 && [api + "courses/" + ids.course, api + "assignments/" + ids.assignment].includes(path)) {
    if (path.startsWith(api + "courses/")) ids.course = null
    ids.assignment = null
    clearSubmission()
    controls()
    save()
    report("204 · Запись удалена")
  }
  return response
}

async function request(user, method, path, data, key) {
  const headers = {"Content-Type": "application/json"}
  let body = JSON.stringify(data)
  if (user) {
    headers.Authorization = await auth(user)
    if (method === "POST") headers["Idempotency-Key"] = key ?? uuid()
  } else {
    const signed = await helper("signature", data)
    body = signed.body
    Object.assign(headers, signed.headers)
  }
  const response = await fetch(path, {method, headers, body})
  const result = response.status === 204 ? null : await response.json()
  const title = method + " " + path + " → " + response.status
  const lines = [title, user || "checker"]
  if (headers["Idempotency-Key"]) lines.push("Idempotency-Key: " + headers["Idempotency-Key"])
  if (data) lines.push(JSON.stringify(data, null, 2))
  lines.push("Ответ", result ? JSON.stringify(result, null, 2) : "Без тела")
  el("result").textContent = lines.join("\n")
  el("response").hidden = false
  if (!response.ok) throw Error(title + " · " + result.error.message)
  if (path === api + "submissions" && ids.submission === result.id) {
    report("201 · Повтор запроса. ID остался прежним, новой попытки нет · " + result.id)
    monitor(result.id)
  } else {
    report(title + " · " + (user || "checker") + (result?.id ? " · ID " + result.id : ""))
    if (response.status === 201) remember(path, result, key)
  }
  return result
}

async function monitor(id, remaining = 20) {
  clearTimeout(timer)
  try {
    const headers = {Authorization: await auth("student")}
    const [response, stats] = await Promise.all([
      fetch(api + "submissions/" + id, {headers}), helper("status/" + id)
    ])
    if (id !== ids.submission) return
    if (!response.ok) throw Error("Статус недоступен · " + response.status)
    const current = await response.json()
    el("stats").textContent = current.status + " · попытка " + current.attempt +
      " · в очереди Redis " + (stats.waiting ?? "—") + " · вызовов checker " + (stats.calls ?? "—")
    if (remaining && current.status !== "COMPLETED") {
      if (current.status === "FAILED") el("stats").textContent += " · ожидаем повтор"
      timer = setTimeout(() => monitor(id, remaining - 1), 1000)
    }
  } catch (error) {
    el("stats").textContent = error.message
  }
}

function action(id, run) {
  el(id).onclick = async () => {
    busy = true
    controls()
    try {
      await run()
    } catch (error) {
      report(error.message, true)
    } finally {
      busy = false
      controls()
    }
  }
}

function clearSubmission() {
  ids.submission = ids.review = null
  el("key").value = uuid()
  el("stats").textContent = "Здесь появится статус решения."
  clearTimeout(timer)
}

action("createCourse", () => request("admin", "POST", api + "courses", course()))
action("createAssignment", () => request("professor", "POST", api + "assignments", assignment()))
action("submit", () => request("student", "POST", api + "submissions", submission(), el("key").value))
action("newKey", () => {
  el("key").value = uuid()
  save()
  report("Новый ключ готов. Следующая сдача создаст новую попытку.")
})
action("refresh", async () => {
  await request("student", "GET", api + "submissions/" + ids.submission)
  await monitor(ids.submission)
})
action("webhook", async () => {
  await request(null, "POST", "/webhooks/checker", eventBody())
  await monitor(ids.submission)
})
const reviewPath = () => api + "submissions/" + ids.submission + "/review"
action("review", async () => {
  const grade = el("grade").valueAsNumber
  if (!Number.isInteger(grade) || grade < 0 || grade > 100) throw Error("Введи целое число от 0 до 100")
  await request("professor", ids.review ? "PATCH" : "POST", reviewPath(), {grade})
  ids.review = true
})
action("readReview", async () => {
  const review = await request("student", "GET", reviewPath())
  ids.review = true
  report("200 · Оценка студента №10 — " + review.grade + " из 100")
})

async function start() {
  controls()
  try {
    await auth("admin", login)
    unlocked = true
    role.value = "auto"
    report(ids.course ? "Можно продолжить с сохранёнными ID." : "Начни с кнопки «1. Создать курс».")
    if (ids.submission) monitor(ids.submission)
  } catch (error) {
    report(error.message, true)
  }
  controls()
  role.onchange = controls
  spec = await (await fetch("/openapi.json")).json()
  ui = SwaggerUIBundle({
    spec: examples(), dom_id: "#swagger-ui", presets: [SwaggerUIBundle.presets.apis],
    layout: "BaseLayout", deepLinking: true, requestInterceptor: intercept, responseInterceptor: trackResponse,
    showMutatedRequest: false, validatorUrl: null, defaultModelsExpandDepth: -1
  })
}
window.addEventListener("DOMContentLoaded", () => start().catch(error => report(error.message, true)))

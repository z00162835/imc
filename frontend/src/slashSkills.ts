export interface SlashSkill {
  id: string
  description: string
}

/** 句首还在写技能名时返回已输入的前缀；已经写出空格后的参数就返回 null，列表收起。 */
export function slashPrefix(text: string): string | null {
  const matched = text.match(/^\/([A-Za-z0-9_-]*)$/)
  return matched ? matched[1].toLowerCase() : null
}

export function filterSlashSkills(skills: SlashSkill[], text: string): SlashSkill[] {
  const prefix = slashPrefix(text)
  if (prefix === null) return []
  return skills.filter((skill) => skill.id.toLowerCase().startsWith(prefix))
}

export function slashInsert(id: string): string {
  return `/${id} `
}

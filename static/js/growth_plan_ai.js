document.addEventListener("DOMContentLoaded", () => {
  const button = document.getElementById("generateAiPlan");
  const focus = document.getElementById("growthPlanFocus");
  const token = document.getElementById("growthPlanCsrfToken");
  const status = document.getElementById("aiPlanStatus");
  const resultPanel = document.getElementById("aiPlanResult");

  if (!button || !token || !status || !resultPanel) return;

  const errorMessage = async (response) => {
    try {
      const result = await response.json();
      return result.error || "Could not generate tasks. Please try again.";
    } catch (_error) {
      return "Unexpected server response. Please try again.";
    }
  };

  button.addEventListener("click", async () => {
    button.disabled = true;
    status.textContent = "Generating tailored tasks…";
    resultPanel.hidden = true;
    try {
      const response = await fetch("/api/ai/growth-plan", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": token.value,
        },
        body: JSON.stringify({ focus: focus?.value || "gaps" }),
      });
      if (!response.ok) throw new Error(await errorMessage(response));
      const result = await response.json();
      const heading = document.createElement("h3");
      heading.style.fontSize = "14px";
      heading.textContent = result.message;
      const list = document.createElement("ol");
      list.style.paddingLeft = "18px";
      list.style.marginTop = "8px";
      result.tasks.forEach((task) => {
        const item = document.createElement("li");
        item.style.marginBottom = "8px";
        const title = document.createElement("strong");
        title.textContent = task.title;
        const description = document.createElement("p");
        description.className = "muted";
        description.style.fontSize = "12.5px";
        description.textContent = `${task.description} (${task.skill_name}, ${task.estimated_minutes} min)`;
        item.append(title, description);
        list.append(item);
      });
      resultPanel.replaceChildren(heading, list);
      resultPanel.hidden = false;
      status.textContent = "";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
});

// Command blocks in answers: which get a Run button, their commands, and which line starts the answer's program.
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
eval(src + "\nglobalThis.codeFiles = codeFiles; globalThis.isCommandBlock = isCommandBlock; " +
     "globalThis.commandLines = commandLines; globalThis.programCommand = programCommand;");
const F = "```";
const answer = `Install the packages first:\n${F}powershell\nnpm install express pug\n${F}\n${F}javascript app.js\nconst express = require("express");\n${F}\n` +
  `${F}pug views/index.pug\nh1 Hi\n${F}\nStart it:\n${F}powershell\nnode app.js\n${F}\n${F}bash\n$ pip install flask\nCollecting flask\n$ python app.py\n${F}\n` +
  `${F}\nsysteminfo\n${F}\n${F}console\nHello world\n${F}\n${F}cmd\necho %PATH%\n${F}\n${F}text\nset of numbers\n${F}`;
const blocks = codeFiles(answer);
const files = blocks.filter(b => b.name);
const out = {
  runnable: blocks.map(b => isCommandBlock(b)),
  tags: blocks.map(b => b.tag),
  lines: commandLines("$ pip install flask\nCollecting flask\n$ python app.py"),
  plain: commandLines("\nnpm install express pug\nnode app.js\n"),
  programs: ["node app.js", "npm install express pug", "npm start", "python app.py", "streamlit run app.py", "java Main", "start index.html"]
    .map(line => programCommand(line, files.concat([{name: "Main.java", language: "java"}, {name: "index.html", language: "html"}]))),
};
console.log(JSON.stringify(out));

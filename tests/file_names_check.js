const fs = require("fs");
eval(fs.readFileSync(process.argv[2], "utf8") + "\nglobalThis.codeFiles = codeFiles;");
const F = "```";
const cases = {
  selectbox: `Here's the corrected code. It uses \`st.selectbox\` to pick a column:\n${F}python\nimport streamlit as st\ndata = None\n${F}\nThen run:\n${F}bash\nstreamlit run main.py\n${F}`,
  write: `Show results with st.write() and \`st.dataframe\`:\n${F}python\nimport streamlit as st\n${F}`,
  heading: `### main.py\n${F}python\nprint(1)\n${F}`,
  bold: `**utils.py**\n${F}python\ndef f(): pass\n${F}`,
  textfence: `**main.py**\n${F}text\nprint(1)\n${F}`,
  reqs: `\`requirements.txt\`\n${F}\nstreamlit\npandas\n${F}`,
  comment: `${F}python\n# app.py\nprint(1)\n${F}`,
  mismatch: `Save as \`index.html\`:\n${F}python\nprint(1)\n${F}`,
  infoname: `${F}python title="app.py"\nprint(1)\n${F}`,
  jsx: `${F}jsx App.js\nexport default () => null\n${F}`,
  pdread: `Use \`pd.read_csv\` here:\n${F}python\nimport pandas as pd\n${F}`,
};
for (const [k, t] of Object.entries(cases)) console.log(k, JSON.stringify(codeFiles(t).map(b => [b.name, b.language])));

//! Top-level structure: `param` / `define` declarations, token-level
//! substitution, and the recursive-descent parser for street blocks and
//! their bodies. [`Script::compile`] is the single entry point that ties
//! tokenizing, substitution, parsing, and lowering together.
//!
//! Pipeline, matching the module's flow diagram in the spec:
//!
//! 1. [`super::token::tokenize`] the whole source once.
//! 2. Harvest `param` descriptions from the comment lines directly above
//!    each declaration, before comments are discarded.
//! 3. [`scan_top_level`] walks the (comment-free) token stream once, at
//!    brace depth zero, splitting it into `param` / `define` declarations
//!    and street-block token spans (street list, optional shorthand `when`
//!    tokens, and body tokens, each still raw/unsubstituted).
//! 4. [`resolve_declarations`] processes the declarations in source order,
//!    substituting each one's own references to earlier params/defines as
//!    it goes (catching self- and forward-references), and builds the
//!    `param` schema.
//! 5. Each street block's `when`/body tokens are substituted once against
//!    the now-complete table (`substitute_tokens`) -- *before* anything
//!    parses them as a condition or a size list, per the spec -- then
//!    parsed by the recursive-descent block/condition/size grammar.
//! 6. [`super::lower::lower`] flattens the parsed blocks into the compiled
//!    `Script`'s rule list.

use std::collections::{BTreeMap, HashMap, HashSet};

use super::ScriptError;
use super::ast::{
    ActionKind, Effect, JamBound, ParamKind, ParamSchema, Script, StmtAst, StreetBlockAst,
};
use super::cond::{self, Dialect, Vars, is_reserved};
use super::lower;
use super::token::{self, Token, TokenKind, expect_punct, is_punct, is_word, line_at, tokenize};
use crate::{SizeSpec, Street};

const MAX_BLOCK_DEPTH: usize = 64;
const MAX_EXPANDED_TOKENS: usize = 1_000_000;

impl<V: Vars> Script<V> {
    /// Compiles a `.tree` script source against `dialect`, applying
    /// `overrides` to any `param` they name. Unknown override keys and
    /// `param` values that do not resolve to a single token are errors.
    pub fn compile(
        source: &str,
        overrides: &BTreeMap<String, String>,
        dialect: &Dialect<V>,
    ) -> Result<Script<V>, ScriptError> {
        let all_tokens = tokenize(source)?;
        let line_info = build_line_info(&all_tokens);
        let significant: Vec<Token> = all_tokens
            .into_iter()
            .filter(|t| !matches!(t.kind, TokenKind::Comment(_)))
            .collect();

        let items = scan_top_level(&significant, dialect)?;
        let mut expansion_budget = MAX_EXPANDED_TOKENS;
        let (resolved, params) = resolve_declarations(
            &items,
            &line_info,
            overrides,
            dialect,
            &mut expansion_budget,
        )?;

        let mut blocks = Vec::with_capacity(items.len());
        for item in &items {
            if let TopLevel::Street(street_item) = item {
                blocks.push(parse_street_block(
                    street_item,
                    &resolved,
                    dialect,
                    &mut expansion_budget,
                )?);
            }
        }

        Ok(Script {
            params,
            rules: lower::lower(blocks),
        })
    }
}

// ---- param description harvesting ----------------------------------------

struct LineInfo {
    has_code: bool,
    comment: Option<String>,
}

/// Builds a per-line summary of `# comment` text and whether the line also
/// carries any non-comment token, from the *full* token stream (comments
/// included). Used to find the run of comment-only lines directly above a
/// `param`.
fn build_line_info(tokens: &[Token]) -> HashMap<usize, LineInfo> {
    let mut map: HashMap<usize, LineInfo> = HashMap::new();
    for token in tokens {
        let entry = map.entry(token.line).or_insert(LineInfo {
            has_code: false,
            comment: None,
        });
        match &token.kind {
            TokenKind::Comment(text) => {
                let stripped = text.strip_prefix('#').unwrap_or(text);
                let stripped = stripped.strip_prefix(' ').unwrap_or(stripped);
                entry.comment = Some(stripped.to_string());
            }
            _ => entry.has_code = true,
        }
    }
    map
}

/// The run of comment-only lines directly above `declaration_line`, oldest
/// first and joined with `\n` -- a `param`'s description. A trailing
/// comment on a code line does not count, since that line's `has_code` is
/// `true`.
fn description_above(
    line_info: &HashMap<usize, LineInfo>,
    declaration_line: usize,
) -> Option<String> {
    let mut lines = Vec::new();
    let mut line = declaration_line;
    while line > 1 {
        line -= 1;
        match line_info.get(&line) {
            Some(info) if !info.has_code && info.comment.is_some() => {
                lines.push(info.comment.clone().expect("checked is_some above"));
            }
            _ => break,
        }
    }
    if lines.is_empty() {
        return None;
    }
    lines.reverse();
    Some(lines.join("\n"))
}

// ---- top-level scan --------------------------------------------------------

struct StreetItem {
    streets: Vec<(String, usize)>,
    when_tokens: Vec<Token>,
    body_tokens: Vec<Token>,
    line: usize,
}

enum TopLevel {
    Param {
        name: String,
        name_line: usize,
        value_token: Token,
    },
    Define {
        name: String,
        name_line: usize,
        tokens: Vec<Token>,
    },
    Street(StreetItem),
}

/// True when `token` can legally start a new top-level item, i.e. is a
/// valid stopping point for a `param`'s single-token value.
fn starts_top_level<V: Vars>(tokens: &[Token], pos: usize, dialect: &Dialect<V>) -> bool {
    match tokens.get(pos).map(|token| &token.kind) {
        Some(TokenKind::Word(word)) => {
            word == "param"
                || word == "define"
                || dialect.streets.iter().any(|(n, _)| n == word)
                || is_punct(tokens, pos + 1, "{")
                || is_punct(tokens, pos + 1, ",")
                || is_word(tokens, pos + 1, "when")
        }
        _ => false,
    }
}

/// Walks the (comment-free) token stream once at brace depth zero, cutting
/// it into `param` / `define` declarations and street-block spans. Nested
/// content inside `{ ... }` is collected as opaque, not-yet-substituted
/// token spans; the block/condition grammar only sees it after
/// substitution (`parse_street_block`).
fn scan_top_level<V: Vars>(
    tokens: &[Token],
    dialect: &Dialect<V>,
) -> Result<Vec<TopLevel>, ScriptError> {
    let mut items = Vec::new();
    let mut i = 0usize;
    while i < tokens.len() {
        match &tokens[i].kind {
            TokenKind::Word(word) if word == "param" => {
                let line = tokens[i].line;
                i += 1;
                let (name, _) = expect_top_level_word(tokens, &mut i, "a param name")?;
                expect_punct(tokens, &mut i, "=")?;
                let equals_line = tokens[i - 1].line;
                if tokens.get(i).is_some_and(|token| token.line > equals_line)
                    && starts_top_level(tokens, i, dialect)
                {
                    return Err(ScriptError {
                        line,
                        message: format!("param {name:?} is missing a value"),
                    });
                }
                let value_token = tokens.get(i).cloned().ok_or_else(|| ScriptError {
                    line,
                    message: format!("param {name:?} is missing a value"),
                })?;
                if matches!(&value_token.kind, TokenKind::Punct("{" | "}")) {
                    return Err(ScriptError {
                        line: value_token.line,
                        message: format!("param {name:?} value cannot be a structural brace"),
                    });
                }
                i += 1;
                if let Some(next) = tokens.get(i)
                    && !starts_top_level(tokens, i, dialect)
                {
                    return Err(ScriptError {
                        line: next.line,
                        message: format!(
                            "param {name:?} value must be a single token: writing e.g. \
                             `param wet = a || b` would silently expand `wet && c` into \
                             `a || b && c` and change its precedence"
                        ),
                    });
                }
                items.push(TopLevel::Param {
                    name,
                    name_line: line,
                    value_token,
                });
            }
            TokenKind::Word(word) if word == "define" => {
                let line = tokens[i].line;
                i += 1;
                let (name, _) = expect_top_level_word(tokens, &mut i, "a define name")?;
                expect_punct(tokens, &mut i, "=")?;
                let equals_line = tokens[i - 1].line;
                let mut condition_tokens: Vec<Token> = Vec::new();
                let mut parens = 0usize;
                while let Some(token) = tokens.get(i) {
                    if token.line > equals_line && starts_top_level(tokens, i, dialect) {
                        if parens > 0 {
                            return Err(ScriptError {
                                line,
                                message: format!("define {name:?} has an unclosed '('"),
                            });
                        }
                        break;
                    }
                    if let Some(previous) = condition_tokens.last()
                        && token.line > previous.line
                        && parens == 0
                        && !matches!(
                            &previous.kind,
                            TokenKind::Punct("&&" | "||" | "==" | "!=" | "<" | "<=" | ">" | ">=")
                        )
                        && !matches!(&previous.kind, TokenKind::Word(word) if word == "in")
                    {
                        break;
                    }
                    match &token.kind {
                        TokenKind::Punct("(") => parens += 1,
                        TokenKind::Punct(")") => parens = parens.saturating_sub(1),
                        _ => {}
                    }
                    condition_tokens.push(token.clone());
                    i += 1;
                }
                if condition_tokens.is_empty() {
                    return Err(ScriptError {
                        line,
                        message: format!("define {name:?} has no condition"),
                    });
                }
                items.push(TopLevel::Define {
                    name,
                    name_line: line,
                    tokens: condition_tokens,
                });
            }
            TokenKind::Word(_) => {
                let start_line = tokens[i].line;
                let mut streets = Vec::new();
                loop {
                    let (name, line) = expect_top_level_word(tokens, &mut i, "a street name")?;
                    streets.push((name, line));
                    if is_punct(tokens, i, ",") {
                        i += 1;
                        continue;
                    }
                    break;
                }
                let mut when_tokens = Vec::new();
                if is_word(tokens, i, "when") {
                    i += 1;
                    loop {
                        let token = tokens.get(i).ok_or_else(|| ScriptError {
                            line: start_line,
                            message: "expected '{' after 'when' condition".to_string(),
                        })?;
                        if is_punct(tokens, i, "{") {
                            break;
                        }
                        when_tokens.push(token.clone());
                        i += 1;
                    }
                    if when_tokens.is_empty() {
                        return Err(ScriptError {
                            line: line_at(tokens, i),
                            message: "expected a condition after 'when'".to_string(),
                        });
                    }
                }
                expect_punct(tokens, &mut i, "{")?;
                let mut depth = 1usize;
                let mut body_tokens = Vec::new();
                loop {
                    let token = tokens.get(i).ok_or_else(|| ScriptError {
                        line: start_line,
                        message: "unterminated block: missing '}'".to_string(),
                    })?;
                    match &token.kind {
                        TokenKind::Punct("{") => {
                            depth += 1;
                            if depth > MAX_BLOCK_DEPTH {
                                return Err(ScriptError {
                                    line: token.line,
                                    message: format!("block nesting exceeds {MAX_BLOCK_DEPTH}"),
                                });
                            }
                            body_tokens.push(token.clone());
                        }
                        TokenKind::Punct("}") => {
                            depth -= 1;
                            if depth == 0 {
                                i += 1;
                                break;
                            }
                            body_tokens.push(token.clone());
                        }
                        _ => body_tokens.push(token.clone()),
                    }
                    i += 1;
                }
                items.push(TopLevel::Street(StreetItem {
                    streets,
                    when_tokens,
                    body_tokens,
                    line: start_line,
                }));
            }
            other => {
                return Err(ScriptError {
                    line: tokens[i].line,
                    message: format!("unexpected token {other:?} at top level"),
                });
            }
        }
    }
    Ok(items)
}

fn expect_top_level_word(
    tokens: &[Token],
    pos: &mut usize,
    what: &str,
) -> Result<(String, usize), ScriptError> {
    match tokens.get(*pos) {
        Some(Token {
            kind: TokenKind::Word(word),
            line,
        }) => {
            let result = (word.clone(), *line);
            *pos += 1;
            Ok(result)
        }
        Some(other) => Err(ScriptError {
            line: other.line,
            message: format!("expected {what}"),
        }),
        None => Err(ScriptError {
            line: line_at(tokens, *pos),
            message: format!("expected {what}"),
        }),
    }
}

// ---- declaration resolution and substitution ------------------------------

enum Resolution {
    Param(Token),
    Define(Vec<Token>),
}

/// Replaces every `Word` token that names a resolved `param` or `define`.
/// A `param` reference becomes its single value token; a `define`
/// reference is spliced in as `( <its tokens> )` -- the parentheses are
/// what make `define wet = a || b` behave correctly when substituted into
/// `wet && c`. Each `Resolution::Define` already holds *fully* resolved
/// tokens (its own references were substituted when it was declared), so
/// this is a single non-recursive pass.
fn substitute_tokens(
    tokens: &[Token],
    resolved: &HashMap<String, Resolution>,
    budget: &mut usize,
) -> Result<Vec<Token>, ScriptError> {
    let mut out = Vec::new();
    for token in tokens {
        let count = match &token.kind {
            TokenKind::Word(word) => match resolved.get(word) {
                Some(Resolution::Define(expanded)) => expanded.len() + 2,
                _ => 1,
            },
            _ => 1,
        };
        if count > *budget {
            return Err(ScriptError {
                line: token.line,
                message: format!("expanded token count exceeds {MAX_EXPANDED_TOKENS}"),
            });
        }
        *budget -= count;
        if let TokenKind::Word(word) = &token.kind
            && let Some(resolution) = resolved.get(word)
        {
            match resolution {
                Resolution::Param(value) => out.push(Token {
                    kind: value.kind.clone(),
                    line: token.line,
                }),
                Resolution::Define(define_tokens) => {
                    out.push(Token {
                        kind: TokenKind::Punct("("),
                        line: token.line,
                    });
                    out.extend(define_tokens.iter().cloned());
                    out.push(Token {
                        kind: TokenKind::Punct(")"),
                        line: token.line,
                    });
                }
            }
            continue;
        }
        out.push(token.clone());
    }
    Ok(out)
}

/// Errors if `tokens` (a `param`'s raw value or a `define`'s raw condition)
/// references itself, or references a param/define declared later in the
/// file. Forward references are rejected outright rather than resolved
/// lazily, so the substitution table can be built with one linear pass and
/// never needs cycle detection.
fn check_self_and_forward_references(
    name: &str,
    tokens: &[Token],
    declared_names: &HashSet<String>,
    resolved: &HashMap<String, Resolution>,
) -> Result<(), ScriptError> {
    for token in tokens {
        if let TokenKind::Word(word) = &token.kind {
            if word == name {
                return Err(ScriptError {
                    line: token.line,
                    message: format!("{name:?} references itself"),
                });
            }
            if declared_names.contains(word) && !resolved.contains_key(word) {
                return Err(ScriptError {
                    line: token.line,
                    message: format!(
                        "{name:?} references {word:?}, which is declared later in the file"
                    ),
                });
            }
        }
    }
    Ok(())
}

fn render_token(kind: &TokenKind) -> String {
    match kind {
        TokenKind::Word(word) => word.clone(),
        TokenKind::Str(text) => format!("\"{text}\""),
        TokenKind::Punct(punct) => (*punct).to_string(),
        TokenKind::Comment(text) => text.clone(),
    }
}

fn infer_param_kind(value_text: &str) -> ParamKind {
    if value_text == "true" || value_text == "false" {
        ParamKind::Bool
    } else if value_text.parse::<f64>().is_ok() {
        ParamKind::Number
    } else {
        ParamKind::Token
    }
}

fn check_finite_numbers(tokens: &[Token]) -> Result<(), ScriptError> {
    for token in tokens {
        if let TokenKind::Word(word) = &token.kind
            && word.parse::<f64>().is_ok_and(|number| !number.is_finite())
        {
            return Err(ScriptError {
                line: token.line,
                message: "condition number must be finite".into(),
            });
        }
    }
    Ok(())
}

/// Processes every `param` / `define` in source order, building the
/// substitution table and the `param` schema. Reserved names and duplicate
/// declarations are rejected up front; each declaration's own references
/// are then checked and substituted using only what has already been
/// resolved, before it is itself marked resolved.
fn resolve_declarations<V: Vars>(
    items: &[TopLevel],
    line_info: &HashMap<usize, LineInfo>,
    overrides: &BTreeMap<String, String>,
    dialect: &Dialect<V>,
    budget: &mut usize,
) -> Result<(HashMap<String, Resolution>, Vec<ParamSchema>), ScriptError> {
    let mut declared_names: HashSet<String> = HashSet::new();
    for item in items {
        let (name, name_line) = match item {
            TopLevel::Param {
                name, name_line, ..
            }
            | TopLevel::Define {
                name, name_line, ..
            } => (name, *name_line),
            TopLevel::Street(_) => continue,
        };
        if is_reserved(name, dialect) {
            return Err(ScriptError {
                line: name_line,
                message: format!(
                    "{name:?} is a reserved name and cannot be used as a param or define"
                ),
            });
        }
        if !declared_names.insert(name.clone()) {
            return Err(ScriptError {
                line: name_line,
                message: format!("{name:?} is already declared"),
            });
        }
    }

    let mut resolved: HashMap<String, Resolution> = HashMap::new();
    let mut params = Vec::new();
    let mut used_overrides: HashSet<String> = HashSet::new();

    for item in items {
        match item {
            TopLevel::Param {
                name,
                name_line,
                value_token,
            } => {
                let mut raw = vec![value_token.clone()];
                if let Some(override_value) = overrides.get(name) {
                    let declared = std::slice::from_ref(value_token);
                    check_self_and_forward_references(name, declared, &declared_names, &resolved)?;
                    if substitute_tokens(declared, &resolved, budget)?.len() != 1 {
                        return Err(ScriptError {
                            line: *name_line,
                            message: format!(
                                "param {name:?} value must be a single token after substitution"
                            ),
                        });
                    }
                    used_overrides.insert(name.clone());
                    let override_tokens: Vec<Token> = token::tokenize(override_value)
                        .map_err(|error| ScriptError {
                            line: *name_line,
                            message: format!(
                                "override for param {name:?} is not valid: {}",
                                error.message
                            ),
                        })?
                        .into_iter()
                        .filter(|t| !matches!(t.kind, TokenKind::Comment(_)))
                        .collect();
                    if override_tokens.len() != 1 {
                        return Err(ScriptError {
                            line: *name_line,
                            message: format!("override for param {name:?} must be a single token"),
                        });
                    }
                    if matches!(&override_tokens[0].kind, TokenKind::Punct("{" | "}")) {
                        return Err(ScriptError {
                            line: *name_line,
                            message: format!(
                                "override for param {name:?} cannot be a structural brace"
                            ),
                        });
                    }
                    raw = override_tokens;
                    raw[0].line = *name_line;
                }
                check_self_and_forward_references(name, &raw, &declared_names, &resolved)?;
                let expanded = substitute_tokens(&raw, &resolved, budget)?;
                if expanded.len() != 1 {
                    return Err(ScriptError {
                        line: *name_line,
                        message: format!(
                            "param {name:?} value must be a single token after substitution"
                        ),
                    });
                }
                let value_text = render_token(&expanded[0].kind);
                check_finite_numbers(&expanded)?;
                params.push(ParamSchema {
                    name: name.clone(),
                    kind: infer_param_kind(&value_text),
                    default: value_text,
                    description: description_above(line_info, *name_line),
                });
                resolved.insert(
                    name.clone(),
                    Resolution::Param(expanded.into_iter().next().expect("checked len == 1")),
                );
            }
            TopLevel::Define { name, tokens, .. } => {
                check_self_and_forward_references(name, tokens, &declared_names, &resolved)?;
                let expanded = substitute_tokens(tokens, &resolved, budget)?;
                check_finite_numbers(&expanded)?;
                let mut pos = 0;
                cond::parse_condition(&expanded, &mut pos, dialect)?;
                if pos != expanded.len() {
                    return Err(ScriptError {
                        line: line_at(&expanded, pos),
                        message: "unexpected token after 'define' condition".to_string(),
                    });
                }
                resolved.insert(name.clone(), Resolution::Define(expanded));
            }
            TopLevel::Street(_) => {}
        }
    }

    for key in overrides.keys() {
        if !used_overrides.contains(key) {
            return Err(ScriptError {
                line: 0,
                message: format!("override {key:?} does not name a declared param"),
            });
        }
    }

    Ok((resolved, params))
}

// ---- street block / body / condition / size-list parsing ------------------

fn parse_street_block<V: Vars>(
    item: &StreetItem,
    resolved: &HashMap<String, Resolution>,
    dialect: &Dialect<V>,
    budget: &mut usize,
) -> Result<StreetBlockAst<V>, ScriptError> {
    let mut seen = HashSet::new();
    let mut streets = Vec::with_capacity(item.streets.len());
    for (name, line) in &item.streets {
        let street: Street = dialect
            .streets
            .iter()
            .find(|(street_name, _)| street_name == name)
            .map(|(_, street)| *street)
            .ok_or_else(|| ScriptError {
                line: *line,
                message: format!("unknown street {name:?}"),
            })?;
        if !seen.insert(name.clone()) {
            return Err(ScriptError {
                line: *line,
                message: format!("street {name:?} is repeated in the same street list"),
            });
        }
        streets.push(street);
    }

    let condition = if item.when_tokens.is_empty() {
        None
    } else {
        let substituted = substitute_tokens(&item.when_tokens, resolved, budget)?;
        let mut pos = 0;
        let condition = cond::parse_condition(&substituted, &mut pos, dialect)?;
        if pos != substituted.len() {
            return Err(ScriptError {
                line: line_at(&substituted, pos),
                message: "unexpected token after 'when' condition".to_string(),
            });
        }
        Some(condition)
    };

    if item.body_tokens.is_empty() {
        return Err(ScriptError {
            line: item.line,
            message: "block body must not be empty".to_string(),
        });
    }
    let body_tokens = substitute_tokens(&item.body_tokens, resolved, budget)?;
    let mut pos = 0;
    let body = parse_body(&body_tokens, &mut pos, dialect, 1)?;
    if pos != body_tokens.len() {
        return Err(ScriptError {
            line: line_at(&body_tokens, pos),
            message: "unexpected token in block body".to_string(),
        });
    }

    Ok(StreetBlockAst {
        streets,
        condition,
        body,
    })
}

fn parse_body<V: Vars>(
    tokens: &[Token],
    pos: &mut usize,
    dialect: &Dialect<V>,
    depth: usize,
) -> Result<Vec<StmtAst<V>>, ScriptError> {
    let mut stmts = Vec::new();
    while *pos < tokens.len() && !is_punct(tokens, *pos, "}") {
        stmts.push(parse_stmt(tokens, pos, dialect, depth)?);
    }
    Ok(stmts)
}

fn parse_braced_body<V: Vars>(
    tokens: &[Token],
    pos: &mut usize,
    dialect: &Dialect<V>,
    depth: usize,
) -> Result<Vec<StmtAst<V>>, ScriptError> {
    let open_line = line_at(tokens, *pos);
    expect_punct(tokens, pos, "{")?;
    if depth >= MAX_BLOCK_DEPTH {
        return Err(ScriptError {
            line: open_line,
            message: format!("block nesting exceeds {MAX_BLOCK_DEPTH}"),
        });
    }
    if is_punct(tokens, *pos, "}") {
        return Err(ScriptError {
            line: open_line,
            message: "block body must not be empty".to_string(),
        });
    }
    let body = parse_body(tokens, pos, dialect, depth + 1)?;
    expect_punct(tokens, pos, "}")?;
    Ok(body)
}

/// The dialect's action word at `pos`, if any, without consuming it.
/// The common-input dialect lists all five actions; the test dialect lists
/// only `bet` and `raise`.
fn peek_action_word<V: Vars>(
    tokens: &[Token],
    pos: usize,
    dialect: &Dialect<V>,
) -> Option<ActionKind> {
    dialect
        .actions
        .iter()
        .copied()
        .find(|action| is_word(tokens, pos, action.name()))
}

fn parse_stmt<V: Vars>(
    tokens: &[Token],
    pos: &mut usize,
    dialect: &Dialect<V>,
    depth: usize,
) -> Result<StmtAst<V>, ScriptError> {
    let line = line_at(tokens, *pos);

    if is_word(tokens, *pos, "when") {
        *pos += 1;
        let condition = cond::parse_condition(tokens, pos, dialect)?;
        let body = parse_braced_body(tokens, pos, dialect, depth)?;
        return Ok(StmtAst::When { condition, body });
    }
    if is_word(tokens, *pos, "if") {
        return parse_if(tokens, pos, dialect, depth);
    }
    if is_word(tokens, *pos, "checkdown") {
        *pos += 1;
        if peek_action_word(tokens, *pos, dialect).is_some() {
            return Err(ScriptError {
                line,
                message: "'checkdown' does not take an action; write 'checkdown' on its own"
                    .to_string(),
            });
        }
        if is_punct(tokens, *pos, "[") {
            return Err(ScriptError {
                line,
                message: "'checkdown' does not take a size list".to_string(),
            });
        }
        return Ok(StmtAst::Action {
            effect: Effect::Checkdown,
            action: None,
            sizes: Vec::new(),
        });
    }
    if is_word(tokens, *pos, "jam") {
        *pos += 1;
        let action_line = line_at(tokens, *pos);
        let action = match peek_action_word(tokens, *pos, dialect) {
            Some(action @ (ActionKind::Bet | ActionKind::Raise)) => action,
            _ => {
                return Err(ScriptError {
                    line: action_line,
                    message: "'jam' takes 'bet' or 'raise'".to_string(),
                });
            }
        };
        *pos += 1;
        let bound = if is_punct(tokens, *pos, ">=") {
            JamBound::AtLeast
        } else if is_punct(tokens, *pos, ">") {
            JamBound::Above
        } else {
            return Err(ScriptError {
                line: line_at(tokens, *pos),
                message: format!(
                    "'jam {}' takes '>=' or '>' and one size literal, e.g. 'jam {} >= 85%stack'",
                    action.name(),
                    action.name()
                ),
            });
        };
        *pos += 1;
        let threshold = parse_size(tokens, pos, dialect)?;
        return Ok(StmtAst::Action {
            effect: Effect::Jam(bound),
            action: Some(action),
            sizes: vec![threshold],
        });
    }
    if is_word(tokens, *pos, "merge") {
        *pos += 1;
        let action_line = line_at(tokens, *pos);
        let action = match peek_action_word(tokens, *pos, dialect) {
            Some(action @ (ActionKind::Bet | ActionKind::Raise)) => action,
            _ => {
                return Err(ScriptError {
                    line: action_line,
                    message: "'merge' takes 'bet' or 'raise'".to_string(),
                });
            }
        };
        *pos += 1;
        if !is_word(tokens, *pos, "within") {
            return Err(ScriptError {
                line: line_at(tokens, *pos),
                message: format!(
                    "'merge {}' takes 'within' and one width, e.g. 'merge {} within 10'",
                    action.name(),
                    action.name()
                ),
            });
        }
        *pos += 1;
        let width_line = line_at(tokens, *pos);
        let width = parse_size(tokens, pos, dialect)?;
        if !width.is_merge_width() {
            return Err(ScriptError {
                line: width_line,
                message: "a 'merge' width is a pot percentage, a 'bb' amount, or a '%stack' / \
                     '%effective' fraction; 'x', 'min', 'a', and 'e' sizes have no width"
                    .to_string(),
            });
        }
        return Ok(StmtAst::Action {
            effect: Effect::Merge,
            action: Some(action),
            sizes: vec![width],
        });
    }

    let effect = if is_word(tokens, *pos, "add") {
        Effect::Add
    } else if is_word(tokens, *pos, "remove") {
        Effect::Remove
    } else if is_word(tokens, *pos, "replace") {
        Effect::Replace
    } else if is_word(tokens, *pos, "force") {
        Effect::Force
    } else {
        return Err(ScriptError {
            line,
            message: "expected a statement ('add' / 'remove' / 'replace' / 'force' / 'jam' / \
                 'merge' / 'checkdown'), 'when', or 'if'"
                .to_string(),
        });
    };
    *pos += 1;

    let action_line = line_at(tokens, *pos);
    let Some(action) = peek_action_word(tokens, *pos, dialect) else {
        let names = dialect
            .actions
            .iter()
            .map(|action| format!("'{}'", action.name()))
            .collect::<Vec<_>>()
            .join(", ");
        return Err(ScriptError {
            line: action_line,
            message: format!("expected one of: {names}"),
        });
    };
    *pos += 1;

    if effect == Effect::Remove {
        if is_punct(tokens, *pos, "[") {
            return Err(ScriptError {
                line: line_at(tokens, *pos),
                message: format!(
                    "'remove' does not take a size list; write 'remove {}' with no sizes",
                    action.name()
                ),
            });
        }
        return Ok(StmtAst::Action {
            effect,
            action: Some(action),
            sizes: Vec::new(),
        });
    }

    let sizes = parse_size_list(tokens, pos, dialect)?;
    Ok(StmtAst::Action {
        effect,
        action: Some(action),
        sizes,
    })
}

fn parse_if<V: Vars>(
    tokens: &[Token],
    pos: &mut usize,
    dialect: &Dialect<V>,
    depth: usize,
) -> Result<StmtAst<V>, ScriptError> {
    *pos += 1; // consume 'if'
    let mut arms = Vec::new();
    let condition = cond::parse_condition(tokens, pos, dialect)?;
    let body = parse_braced_body(tokens, pos, dialect, depth)?;
    arms.push((condition, body));

    let mut else_body = None;
    while is_word(tokens, *pos, "else") {
        *pos += 1;
        if is_word(tokens, *pos, "if") {
            if arms.len() >= MAX_BLOCK_DEPTH {
                return Err(ScriptError {
                    line: line_at(tokens, *pos),
                    message: format!("if chain exceeds {MAX_BLOCK_DEPTH} conditional arms"),
                });
            }
            *pos += 1;
            let condition = cond::parse_condition(tokens, pos, dialect)?;
            let body = parse_braced_body(tokens, pos, dialect, depth)?;
            arms.push((condition, body));
            continue;
        }
        let body = parse_braced_body(tokens, pos, dialect, depth)?;
        else_body = Some(body);
        break;
    }

    Ok(StmtAst::If { arms, else_body })
}

fn parse_size_list<V: Vars>(
    tokens: &[Token],
    pos: &mut usize,
    dialect: &Dialect<V>,
) -> Result<Vec<SizeSpec>, ScriptError> {
    expect_punct(tokens, pos, "[")?;
    let mut sizes = Vec::new();
    if !is_punct(tokens, *pos, "]") {
        loop {
            sizes.push(parse_size(tokens, pos, dialect)?);
            if is_punct(tokens, *pos, ",") {
                *pos += 1;
                continue;
            }
            break;
        }
    }
    expect_punct(tokens, pos, "]")?;
    Ok(sizes)
}

/// One size literal at `pos`, parsed with the dialect's size grammar.
fn parse_size<V: Vars>(
    tokens: &[Token],
    pos: &mut usize,
    dialect: &Dialect<V>,
) -> Result<SizeSpec, ScriptError> {
    let token_line = line_at(tokens, *pos);
    let text = match tokens.get(*pos).map(|t| &t.kind) {
        Some(TokenKind::Word(word)) => word.clone(),
        _ => {
            return Err(ScriptError {
                line: token_line,
                message: "expected a size literal".to_string(),
            });
        }
    };
    *pos += 1;
    match dialect.size_parser {
        Some(parse) => parse(&text),
        None => SizeSpec::parse(&text),
    }
    .map_err(|error| ScriptError {
        line: token_line,
        message: error.to_string(),
    })
}

#[cfg(test)]
mod tests {
    use super::super::cond::TEST_DIALECT;
    use super::super::{CmpOp, Condition, Literal, RuleContext, TreeVar};
    use super::*;
    use crate::BoardFacts;

    fn compile(source: &str) -> Result<Script<TreeVar>, ScriptError> {
        Script::compile(source, &BTreeMap::new(), &TEST_DIALECT)
    }

    fn compile_with(
        source: &str,
        overrides: &[(&str, &str)],
    ) -> Result<Script<TreeVar>, ScriptError> {
        let overrides = overrides
            .iter()
            .map(|(k, v)| (k.to_string(), v.to_string()))
            .collect();
        Script::compile(source, &overrides, &TEST_DIALECT)
    }

    #[test]
    fn shorthand_when_requires_a_condition() {
        assert!(compile("flop when { checkdown }").is_err());
        assert!(compile("flop when unopened { checkdown }").is_ok());
    }

    #[test]
    fn unused_define_must_be_a_complete_condition() {
        assert!(compile("define bad = unknown\nflop { checkdown }").is_err());
        assert!(compile("define bad = unopened unopened\nflop { checkdown }").is_err());
        assert!(compile("define good = unopened\nflop { checkdown }").is_ok());
    }

    #[test]
    fn define_continues_only_while_incomplete() {
        for source in [
            "define wet = (unopened\n || cbet)\nflop when wet { checkdown }",
            "define wet = unopened ||\n cbet\nflop when wet { checkdown }",
            "define shallow = spr <=\n 2\nflop when shallow { checkdown }",
        ] {
            assert!(compile(source).is_ok(), "{source}");
        }
        let error = compile("define wet = unopened flop { checkdown }").unwrap_err();
        assert_eq!(error.line, 1);
        assert!(error.message.contains("unexpected token"));
        assert!(compile("define wet = unopened\n|| cbet\nflop { checkdown }").is_err());
        let error = compile("define x =\nflop { checkdown }").unwrap_err();
        assert_eq!(error.line, 1);
        assert!(error.message.contains("has no condition"));
        let error = compile("define x = (unopened\nflop { checkdown }").unwrap_err();
        assert_eq!(error.line, 1);
        assert!(error.message.contains("unclosed"));
    }

    #[test]
    fn param_boundary_reports_unknown_street_and_missing_value() {
        for street in ["postflop", "Flop", "flp"] {
            let error = compile(&format!("param cb = 33%\n{street} {{ checkdown }}")).unwrap_err();
            assert_eq!(error.line, 2);
            assert!(
                error.message.contains("unknown street"),
                "{}",
                error.message
            );
        }
        let error = compile("param cb =\nflop { checkdown }").unwrap_err();
        assert_eq!(error.line, 1);
        assert!(error.message.contains("missing a value"));
        assert!(
            compile("param cb = a || b\nflop { checkdown }")
                .unwrap_err()
                .message
                .contains("single token")
        );
    }

    #[test]
    fn block_nesting_and_total_expansion_are_bounded() {
        let source = format!(
            "flop {{ {} checkdown {} }}",
            "when unopened { ".repeat(MAX_BLOCK_DEPTH),
            " }".repeat(MAX_BLOCK_DEPTH)
        );
        let error = compile(&source).unwrap_err();
        assert!(error.message.contains("block nesting"));
        assert_eq!(error.line, 1);

        let mut source = String::from("define d0 = unopened\n");
        for i in 1..25 {
            source.push_str(&format!("define d{i} = d{} || d{}\n", i - 1, i - 1));
        }
        let error = compile(&source).unwrap_err();
        assert!(
            error.message.contains("expanded token count"),
            "{}",
            error.message
        );
        assert!(error.line > 1);
    }

    #[test]
    fn braces_cannot_bypass_nesting_limit_through_params() {
        for brace in ["{", "}"] {
            let error = compile(&format!("param p = {brace}\nflop {{ checkdown }}")).unwrap_err();
            assert!(error.message.contains("structural brace"));
            let error =
                compile_with("param p = 33%\nflop { checkdown }", &[("p", brace)]).unwrap_err();
            assert!(error.message.contains("structural brace"));
        }
        let source = format!(
            "param o = {{\nparam c = }}\nflop {{ {} checkdown {} }}",
            "when unopened o ".repeat(MAX_BLOCK_DEPTH + 1),
            "c ".repeat(MAX_BLOCK_DEPTH + 1)
        );
        assert!(
            compile(&source)
                .unwrap_err()
                .message
                .contains("structural brace")
        );

        let body = format!(
            "{} checkdown {}",
            "when unopened { ".repeat(MAX_BLOCK_DEPTH),
            " }".repeat(MAX_BLOCK_DEPTH)
        );
        let tokens = tokenize(&body).unwrap();
        let error = parse_body(&tokens, &mut 0, &TEST_DIALECT, 1).unwrap_err();
        assert!(error.message.contains("block nesting"));
    }

    #[test]
    fn conditional_arm_count_is_bounded() {
        let source = format!(
            "flop {{ if unopened {{ checkdown }}\n{} }}",
            "else if unopened { checkdown }\n".repeat(MAX_BLOCK_DEPTH - 1)
        );
        assert!(compile(&source).is_ok());
        let source = format!(
            "flop {{ if unopened {{ checkdown }}\n{} }}",
            "else if unopened { checkdown }\n".repeat(MAX_BLOCK_DEPTH)
        );
        let error = compile(&source).unwrap_err();
        assert_eq!(error.line, MAX_BLOCK_DEPTH + 1);
        assert!(error.message.contains("if chain exceeds"));
    }

    fn base_ctx() -> RuleContext {
        RuleContext {
            board: BoardFacts::new(&[
                "2h".parse().unwrap(),
                "7d".parse().unwrap(),
                "Kc".parse().unwrap(),
            ]),
            ..RuleContext::fixture()
        }
    }

    const SPEC_COMPLETE_TREE: &str = r#"
param cb     = 33
param barrel = 66
define wet   = flush_possible || straight_possible

flop {
  when donk {
    remove bet
  }
  when cbet {
    replace bet [cb]
    when wet { replace bet [cb, 75%] }
  }
  when aggressions == 1 {
    replace raise [3x]
    when spr <= 3 { replace raise [a] }
  }
}

turn when unopened {
  if donk          { remove bet }
  else if spr <= 2 { force bet [a] }
  else             { replace bet [barrel] }
}

river {
  when unopened { replace bet [barrel, a] }
  when facing_pct >= 75 { remove raise }
}

turn, river when monotone {
  checkdown
}
"#;

    /// The spec's "`.tree` の完全な形" complete example must compile, with
    /// the exact rule count, streets, and effects it implies: 2 rules for
    /// the flop `donk`/`cbet` block plus 2 nested + 2 for `aggressions==1`
    /// (4 total on flop: donk, cbet, cbet&&wet, aggressions==1,
    /// aggressions==1&&spr<=3 -- 5 actually, see the assertion below), 3 for
    /// the `turn when unopened` if/else-if/else, 2 for river's own block,
    /// and 2 for the trailing `turn, river when monotone { checkdown }`
    /// (one per street).
    #[test]
    fn spec_complete_tree_compiles_with_the_expected_rule_shape() {
        let script = compile(SPEC_COMPLETE_TREE).unwrap();

        assert_eq!(script.params.len(), 2);
        assert_eq!(script.params[0].name, "cb");
        assert_eq!(script.params[0].default, "33");
        assert_eq!(script.params[0].kind, ParamKind::Number);
        assert_eq!(script.params[1].name, "barrel");
        assert_eq!(script.params[1].default, "66");

        // flop: donk, cbet, cbet&&wet, aggressions==1, aggressions==1&&spr<=3
        let flop_rules: Vec<_> = script
            .rules
            .iter()
            .filter(|r| r.street == Street::Flop)
            .collect();
        assert_eq!(flop_rules.len(), 5);

        // turn: unopened&&donk, unopened&&!donk&&spr<=2, unopened&&!donk&&!(spr<=2),
        // plus the trailing monotone checkdown block.
        let turn_rules: Vec<_> = script
            .rules
            .iter()
            .filter(|r| r.street == Street::Turn)
            .collect();
        assert_eq!(turn_rules.len(), 4);
        assert_eq!(turn_rules[3].effect, Effect::Checkdown);

        // river: unopened, facing_pct>=75, plus the trailing monotone checkdown.
        let river_rules: Vec<_> = script
            .rules
            .iter()
            .filter(|r| r.street == Street::River)
            .collect();
        assert_eq!(river_rules.len(), 3);
        assert_eq!(river_rules[2].effect, Effect::Checkdown);

        assert_eq!(script.rules.len(), 5 + 4 + 3);
    }

    #[test]
    fn param_override_replaces_the_effective_value() {
        let script = compile_with(SPEC_COMPLETE_TREE, &[("cb", "50")]).unwrap();
        assert_eq!(script.params[0].default, "50");
    }

    #[test]
    fn overrides_do_not_hide_invalid_param_declarations() {
        for (source, name, expected) in [
            ("param cb = cb\nflop { checkdown }", "cb", "itself"),
            (
                "param early = late\nparam late = 33%\nflop { checkdown }",
                "early",
                "declared later",
            ),
            (
                "define wet = paired\nparam p = wet\nflop { checkdown }",
                "p",
                "single token after substitution",
            ),
        ] {
            let error = compile_with(source, &[(name, "50%")]).unwrap_err();
            assert!(error.message.contains(expected), "{}", error.message);
        }
    }

    #[test]
    fn parameters_thresholds_and_widths_share_size_units() {
        let script = compile_with(
            "param size = 0.5\nflop { replace bet [size, 10c, 33%] jam bet >= 2bb merge bet within 0.5 }",
            &[("size", "2")],
        ).unwrap();
        assert_eq!(
            script.rules[0].sizes,
            vec![
                SizeSpec::ToBb { value: 2.0 },
                SizeSpec::ToChips { value: 10 },
                SizeSpec::PotAfterCall { fraction: 0.33 },
            ]
        );
        assert_eq!(script.rules[1].sizes, vec![SizeSpec::ToBb { value: 2.0 }]);
        assert_eq!(script.rules[2].sizes, vec![SizeSpec::ToBb { value: 0.5 }]);
    }

    #[test]
    fn jam_takes_a_wager_kind_a_lower_bound_and_one_threshold() {
        let script = compile("param t = 85%stack\nturn { jam bet >= t jam raise > 150% }").unwrap();
        assert_eq!(script.rules[0].effect, Effect::Jam(JamBound::AtLeast));
        assert_eq!(script.rules[0].action, Some(ActionKind::Bet));
        assert_eq!(
            script.rules[0].sizes,
            vec![SizeSpec::StackFraction { fraction: 0.85 }]
        );
        assert_eq!(script.rules[1].effect, Effect::Jam(JamBound::Above));
        assert_eq!(script.rules[1].action, Some(ActionKind::Raise));
        assert_eq!(
            script.rules[1].sizes,
            vec![SizeSpec::PotAfterCall { fraction: 1.5 }]
        );
        for bad in [
            "turn { jam check >= 85%stack }",
            "turn { jam raise <= 85%stack }",
            "turn { jam raise == 85%stack }",
            "turn { jam raise >= [85%stack] }",
            "turn { jam raise 85%stack }",
            "turn { jam >= 85%stack }",
            "turn { jam raise >= 85%stack, 90%stack }",
            "param jam = 33\nflop { replace bet [jam] }",
        ] {
            assert!(compile(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn merge_takes_a_wager_kind_within_and_one_width() {
        let script =
            compile("param w = 10%\nflop { merge bet within w merge raise within 5%stack }")
                .unwrap();
        assert_eq!(script.rules[0].effect, Effect::Merge);
        assert_eq!(script.rules[0].action, Some(ActionKind::Bet));
        assert_eq!(
            script.rules[0].sizes,
            vec![SizeSpec::PotAfterCall { fraction: 0.1 }]
        );
        assert_eq!(script.rules[1].action, Some(ActionKind::Raise));
        assert_eq!(
            script.rules[1].sizes,
            vec![SizeSpec::StackFraction { fraction: 0.05 }]
        );
        for bad in [
            "flop { merge call within 10 }",
            "flop { merge bet 10 }",
            "flop { merge bet <= 10 }",
            "flop { merge bet within [10] }",
            "flop { merge bet within 10, 20 }",
            "flop { merge within 10 }",
            "flop { merge bet within 3x }",
            "flop { merge bet within min }",
            "flop { merge bet within a }",
            "flop { merge bet within e }",
            "flop { merge bet within 2e }",
            "param within = 10\nflop { replace bet [within] }",
            "param merge = 10\nflop { replace bet [merge] }",
        ] {
            assert!(compile(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn param_with_two_tokens_is_rejected() {
        let error = compile("param wet = a || b\nflop { checkdown }").unwrap_err();
        assert!(error.message.contains("single token"), "{}", error.message);
    }

    #[test]
    fn unknown_override_key_is_rejected() {
        let error = compile_with(SPEC_COMPLETE_TREE, &[("nope", "1")]).unwrap_err();
        assert!(error.message.contains("nope"));
    }

    #[test]
    fn reserved_name_param_is_rejected() {
        for reserved in [
            "paired",
            "flop_players",
            "a",
            "min",
            "true",
            "when",
            "flop",
            "bet",
        ] {
            let source = format!("param {reserved} = 1\nflop {{ checkdown }}");
            let error = compile(&source).unwrap_err();
            assert!(
                error.message.contains(reserved),
                "{}: {}",
                reserved,
                error.message
            );
        }
    }

    #[test]
    fn reserved_name_define_is_rejected() {
        let error = compile("define paired = true\nflop { checkdown }").unwrap_err();
        assert!(error.message.contains("paired"));
    }

    #[test]
    fn reserved_name_rules_apply_to_unavailable_variables() {
        let dialect = Dialect {
            vars: TreeVar::BOARD_INDEPENDENT,
            ..TEST_DIALECT
        };
        for (source, expected) in [
            (
                "param paired = true\nflop { checkdown }",
                "\"paired\" is a reserved name and cannot be used as a param or define",
            ),
            (
                "define paired = unopened\nflop when paired { checkdown }",
                "\"paired\" is a reserved name and cannot be used as a param or define",
            ),
            (
                "flop when position == paired { checkdown }",
                "right side must be a literal, not variable \"paired\"",
            ),
            (
                "flop when paired { checkdown }",
                "unknown identifier \"paired\"",
            ),
        ] {
            let error = Script::compile(source, &BTreeMap::new(), &dialect).unwrap_err();
            assert_eq!(error.message, expected, "{source}");
        }
        let script = Script::compile(
            "flop when position == \"paired\" { checkdown }",
            &BTreeMap::new(),
            &dialect,
        )
        .unwrap();
        assert_eq!(
            script.rules[0].condition,
            Condition::Compare {
                var: TreeVar::Position,
                op: CmpOp::Eq,
                value: Literal::Text("paired".into()),
            }
        );
    }

    #[test]
    fn self_reference_is_rejected() {
        let error = compile("define wet = wet || paired\nflop { checkdown }").unwrap_err();
        assert!(error.message.contains("itself"), "{}", error.message);
    }

    #[test]
    fn forward_reference_is_rejected() {
        let source = "define wet = dry || paired\ndefine dry = !paired\nflop { checkdown }";
        let error = compile(source).unwrap_err();
        assert!(
            error.message.contains("declared later"),
            "{}",
            error.message
        );
    }

    /// `define wet = paired || monotone` used as `wet && rainbow` must
    /// become `(paired || monotone) && rainbow`, not
    /// `paired || (monotone && rainbow)`.
    #[test]
    fn define_is_parenthesized_when_substituted() {
        let source = "define wet = paired || monotone\nflop when wet && rainbow { checkdown }";
        let script = compile(source).unwrap();
        assert_eq!(script.rules.len(), 1);
        let condition = &script.rules[0].condition;

        // paired, not monotone, not rainbow: `(paired || monotone) && rainbow`
        // is false (not rainbow); the wrong parse `paired || (monotone &&
        // rainbow)` would be true. This board is paired and two-tone (not
        // rainbow, not monotone).
        let mut ctx = base_ctx();
        ctx.board = BoardFacts::new(&[
            "9h".parse().unwrap(),
            "9d".parse().unwrap(),
            "2h".parse().unwrap(),
        ]);
        assert!(
            !condition.eval(&ctx),
            "wrong parse would wrongly match a paired non-rainbow board"
        );

        // paired, rainbow: both parses agree true, not discriminating.
        // monotone, rainbow is impossible, so instead check a genuinely
        // rainbow non-paired-non-monotone board is false under the correct
        // parse (since (paired||monotone) is false) but the wrong parse
        // `paired || (monotone && rainbow)` is also false here -- so use
        // the paired-and-two-tone board above as the discriminator, which
        // already distinguishes the two parses.
        let mut rainbow_ctx = base_ctx();
        rainbow_ctx.board = BoardFacts::new(&[
            "9h".parse().unwrap(),
            "9d".parse().unwrap(),
            "2s".parse().unwrap(),
        ]);
        assert!(
            condition.eval(&rainbow_ctx),
            "paired and rainbow should match under either parse"
        );
    }

    #[test]
    fn duplicate_street_in_one_list_is_rejected() {
        let error = compile("flop, flop { checkdown }").unwrap_err();
        assert!(error.message.contains("repeated"), "{}", error.message);
    }

    #[test]
    fn same_street_in_two_blocks_is_accepted() {
        let source = "flop { checkdown }\nflop when paired { checkdown }";
        let script = compile(source).unwrap();
        assert_eq!(script.rules.len(), 2);
    }

    #[test]
    fn empty_body_is_rejected_at_every_level() {
        assert!(compile("flop { }").is_err());
        assert!(compile("flop { when paired { } }").is_err());
        assert!(compile("flop { if paired { } }").is_err());
    }

    #[test]
    fn checkdown_with_action_or_sizes_is_rejected() {
        assert!(compile("flop { checkdown bet }").is_err());
        assert!(compile("flop { checkdown [33] }").is_err());
    }

    #[test]
    fn remove_with_sizes_is_rejected() {
        let error = compile("flop { remove bet [33] }").unwrap_err();
        assert!(error.message.contains("does not take a size list"));
    }

    #[test]
    fn add_with_empty_sizes_is_accepted() {
        let script = compile("flop { add bet [] }").unwrap();
        assert_eq!(script.rules[0].sizes, Vec::new());
    }

    #[test]
    fn unknown_identifier_in_a_condition_is_rejected() {
        for name in [
            "limpers",
            "flats",
            "squeeze",
            "open_cold_calls",
            "preflop_participant",
            "in_position_to_last_aggressor",
        ] {
            let source = format!("flop when {name} {{ checkdown }}");
            let error = compile(&source).unwrap_err();
            assert!(error.message.contains(name), "{name}: {}", error.message);
        }
    }

    #[test]
    fn type_errors_are_rejected() {
        assert!(compile("flop when spr { checkdown }").is_err());
        assert!(compile("flop when paired > 1 { checkdown }").is_err());
        assert!(compile("flop when high_card >= \"A\" { checkdown }").is_err());
        assert!(compile("flop when cbet == 3 { checkdown }").is_err());
    }

    #[test]
    fn errors_carry_a_plausible_line_number() {
        let source = "flop {\n  when spr {\n    checkdown\n  }\n}";
        let error = compile(source).unwrap_err();
        assert_eq!(error.line, 2);

        let source = "param cb = 33\n\nflop {\n  unknown_var\n}";
        let error = compile(source).unwrap_err();
        assert_eq!(error.line, 4);
    }

    #[test]
    fn param_description_is_the_comment_run_directly_above() {
        let source = "# c-bet size (pot %)\n# second line\nparam cb = 33\nflop { checkdown }";
        let script = compile(source).unwrap();
        assert_eq!(
            script.params[0].description.as_deref(),
            Some("c-bet size (pot %)\nsecond line")
        );
    }

    #[test]
    fn trailing_comment_on_the_param_line_is_not_a_description() {
        let source = "param cb = 33 # trailing, not a description\nflop { checkdown }";
        let script = compile(source).unwrap();
        assert_eq!(script.params[0].description, None);
    }
}

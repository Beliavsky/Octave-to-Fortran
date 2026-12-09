function r = find_root(f, x0)
  % wrapper that passes a function handle on to fzero
  r = fzero(f, x0);
end

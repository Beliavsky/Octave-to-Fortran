% a for loop over a range of real scalars is counted, its elements as colon gives them (the range is not built: a loop over 1:2147483647 that returns early works)
function xrealloop()
  for x = 0:0.1:0.35
    fprintf('%.17g ', x);
  end
  fprintf('\n');
  a = 1.5; b = 4;
  for x = a:b
    fprintf('%g ', x);
  end
  fprintf('\n');
  for x = b:-0.75:a
    fprintf('%.17g ', x);
  end
  fprintf('\n');
  n = 0;
  for x = b:a
    n = n + 1;
  end
  disp(n)
  disp(find_first(1, 2147483647, 12345))
end
function j = find_first(a, b, c)
  j = -1;
  for i = a:b
    if (i * 2 == 2 * c)
      j = i;
      return
    end
  end
end
